"""Kontrola nasbíraných dat před/po (spustit hned po focení a vážení).

    python -m training.check_sber                  # kontroluje data/fnusa
    python training/check_sber.py --data data/fnusa_syntetika

Ověří:
  - páry <id>_pred.jpg / <id>_po.jpg (úplnost, doporučený tvar id),
  - vahy.csv: sloupce, formát hodnot, jednotky (gramy, ne %), vazbu na fotky,
    a pokud je k dispozici jídelníček, že receptura existuje pro dané datum/jídlo/dietu,
  - kalibrace_misky/kalibrace.csv: sloupce foto,podil, fotky, úrovně náplně.
Konec s kódem 1, pokud je nějaká CHYBA (UPOZORNĚNÍ nevadí).
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

KOREN = Path(__file__).resolve().parents[1]
SLOUPCE = ["id", "datum", "jidlo", "dieta", "receptura", "gramy_pred", "gramy_po"]
JIDLA = {"Sn", "Př", "Ob", "Sv", "Ve", "V2"}
PRIPONY = (".jpg", ".jpeg", ".JPG", ".JPEG")
TVAR_ID = re.compile(r"^\d{4}-\d{2}-\d{2}_[A-Za-zř0-9]+_\d+_\d+$")
JIDELNICEK = KOREN / "hack-jak-brno-kolik-toho-pacient-snedl" / "nutricni-hodnoty-receptury-doplnene.csv"


class Hlaseni:
    def __init__(self) -> None:
        self.chyby: list[str] = []
        self.upozorneni: list[str] = []

    def chyba(self, t: str) -> None:
        self.chyby.append(t)

    def pozor(self, t: str) -> None:
        self.upozorneni.append(t)


def cislo(s: str) -> float | None:
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None


def fotky(slozka: Path, h: Hlaseni) -> set[str]:
    pred: set[str] = set()
    po: set[str] = set()
    for f in slozka.iterdir():
        if not f.is_file() or not f.name.endswith(PRIPONY):
            continue
        jm = f.name.rsplit(".", 1)[0]
        if jm.endswith("_pred"):
            pred.add(jm[: -len("_pred")])
        elif jm.endswith("_po"):
            po.add(jm[: -len("_po")])
        else:
            h.pozor(f"{f.name}: název nekončí _pred ani _po – do kontroly nezahrnuto")
    for i in sorted(pred - po):
        h.chyba(f"{i}: chybí fotka PO ({i}_po.jpg)")
    for i in sorted(po - pred):
        h.chyba(f"{i}: chybí fotka PŘED ({i}_pred.jpg)")
    pary = pred & po
    spatny_tvar = [i for i in sorted(pary) if not TVAR_ID.match(i) and not i.startswith("syn_")]
    if spatny_tvar:
        h.pozor(f"id mimo doporučený tvar <datum>_<jidlo>_<dieta>_<poradi>: {', '.join(spatny_tvar[:5])}" + (" …" if len(spatny_tvar) > 5 else ""))
    return pary


def nacti_jidelnicek() -> set[tuple[str, str, str, str]] | None:
    if not JIDELNICEK.exists():
        return None
    with open(JIDELNICEK, encoding="utf-8") as fh:
        return {(r["datum"], r["jidlo"], r["dieta"], r["receptura"]) for r in csv.DictReader(fh)}


def vahy(slozka: Path, pary: set[str], h: Hlaseni) -> None:
    soubor = slozka / "vahy.csv"
    if not soubor.exists():
        h.chyba("vahy.csv chybí (šablona: training/templates/vahy.csv)")
        return
    with open(soubor, encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        hlavicka = rd.fieldnames or []
        radky = list(rd)
    chybi = [c for c in SLOUPCE if c not in hlavicka]
    if chybi:
        h.chyba(f"vahy.csv: chybí sloupce {', '.join(chybi)} (očekávané: {','.join(SLOUPCE)})")
        return
    if not radky:
        h.chyba("vahy.csv: žádné řádky")
        return
    jid = nacti_jidelnicek()
    po_id: dict[str, int] = defaultdict(int)
    vsechny_pred: list[float] = []
    for n, r in enumerate(radky, start=2):
        kde = f"vahy.csv ř. {n} ({r['id']}, {r['receptura'][:30]})"
        po_id[r["id"]] += 1
        if r["id"] not in pary:
            h.chyba(f"{kde}: k id nejsou obě fotky")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", r["datum"]):
            h.chyba(f"{kde}: datum musí být RRRR-MM-DD, je '{r['datum']}'")
        if r["jidlo"] not in JIDLA:
            h.chyba(f"{kde}: jidlo '{r['jidlo']}' není z {sorted(JIDLA)}")
        if not r["dieta"].strip().isdigit():
            h.chyba(f"{kde}: dieta musí být číslo sloupce jídelníčku (štítek 2 = dieta 4), je '{r['dieta']}'")
        if not r["receptura"].strip():
            h.chyba(f"{kde}: prázdná receptura")
        gp, go = cislo(r["gramy_pred"]), cislo(r["gramy_po"])
        if gp is None or gp <= 0:
            h.chyba(f"{kde}: gramy_pred musí být kladné číslo, je '{r['gramy_pred']}'")
            continue
        if go is None or go < 0:
            h.chyba(f"{kde}: gramy_po musí být číslo ≥ 0 (snězeno celé = 0), je '{r['gramy_po']}'")
            continue
        vsechny_pred.append(gp)
        if go > gp * 1.05:
            h.chyba(f"{kde}: zbylo víc, než bylo ({go} g > {gp} g) – prohozené sloupce nebo tára?")
        if jid is not None and (r["datum"], r["jidlo"], r["dieta"], r["receptura"]) not in jid:
            h.pozor(f"{kde}: receptura není v jídelníčku pro {r['datum']} / {r['jidlo']} / dieta {r['dieta']} – zkontrolovat přesný název")
    for i in sorted(pary - set(po_id)):
        h.chyba(f"{i}: pár fotek nemá žádný řádek ve vahy.csv")
    if vsechny_pred and all(abs(g - 100) < 1e-9 for g in vsechny_pred):
        msg = "vahy.csv: všechna gramy_pred = 100 → vypadá to na % porce, ne na gramy"
        if "synteticke" in hlavicka:
            h.pozor(msg + " (syntetická data: očekávané)")
        else:
            h.chyba(msg + " – reálná data musí být v gramech")


def kalibrace(slozka: Path, h: Hlaseni) -> None:
    kal = slozka / "kalibrace_misky"
    soubor = kal / "kalibrace.csv"
    if not soubor.exists():
        h.pozor("kalibrace_misky/kalibrace.csv chybí – kalibrace polévkové misky zatím neudělaná")
        return
    with open(soubor, encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        hlavicka = rd.fieldnames or []
        radky = list(rd)
    if hlavicka[:2] != ["foto", "podil"]:
        h.chyba(f"kalibrace.csv: sloupce musí být foto,podil, jsou {','.join(hlavicka)}")
        return
    if not radky:
        h.pozor("kalibrace.csv: zatím žádné řádky")
        return
    urovne: dict[float, int] = defaultdict(int)
    for n, r in enumerate(radky, start=2):
        p = cislo(r["podil"])
        if not (kal / r["foto"]).exists():
            h.chyba(f"kalibrace.csv ř. {n}: fotka {r['foto']} ve složce kalibrace_misky/ není")
        if p is None or not (0 < p <= 1):
            h.chyba(f"kalibrace.csv ř. {n}: podil musí být v (0; 1], je '{r['podil']}'")
            continue
        urovne[round(p, 3)] += 1
    if 1.0 not in urovne:
        h.chyba("kalibrace: chybí plná miska (podil 1)")
    if len(urovne) < 4:
        h.chyba(f"kalibrace: jen {len(urovne)} úrovní náplně, potřeba aspoň 4 (ideálně 1 / 0,75 / 0,5 / 0,25 / 0,1)")
    malo = [str(u) for u, k in sorted(urovne.items()) if k < 2]
    if malo:
        h.pozor(f"kalibrace: úrovně s méně než 2 fotkami: {', '.join(malo)}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=KOREN / "data" / "fnusa", help="složka s daty (výchozí data/fnusa)")
    a = ap.parse_args()
    slozka = a.data if a.data.is_absolute() else (Path.cwd() / a.data)
    if not slozka.exists():
        slozka = KOREN / a.data
    h = Hlaseni()
    if not slozka.is_dir():
        print(f"CHYBA: složka {a.data} neexistuje")
        return 1
    pary = fotky(slozka, h)
    vahy(slozka, pary, h)
    kalibrace(slozka, h)
    print(f"Kontrola {slozka}: {len(pary)} úplných párů")
    for t in h.chyby:
        print(f"  CHYBA        {t}")
    for t in h.upozorneni:
        print(f"  UPOZORNĚNÍ   {t}")
    if not h.chyby:
        print("  OK – žádné chyby" + (" (viz upozornění)" if h.upozorneni else ""))
    return 1 if h.chyby else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
