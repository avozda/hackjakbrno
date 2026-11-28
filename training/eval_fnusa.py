"""Odhad pipeline proti váze na párech FNUSA před/po – jeden příkaz, report do runs/.

    .venv/Scripts/python.exe -m training.eval_fnusa                              # data/fnusa (oběd)
    .venv/Scripts/python.exe -m training.eval_fnusa --data data/fnusa_syntetika  # generálka
    ... --odhadce pipeline,food_r1   víc odhadců vedle sebe nad stejnými páry (pipeline | food_r1 | hosted)
    ... --odhadce hosted --povolit-hosted   POŠLE FOTKY do hostovaného modelu – spouští jen uživatel sám, svým klíčem
    ... --hosted-varianty v1,v2,v2+check,v2+crops --max-paru 4 --povolit-hosted   varianty Gemini vedle pipeline
    ... --limit 10        jen prvních 10 párů (rychlá zkouška)
    ... --data data/fnusa_generovane   kontrolní sada (popisky.csv místo vahy.csv): pořadí, pásma, ≤ 50 %, pravidla
    ... --data data/food_waste_bb      jen fotka po (16 talířů, vážené zbytky): odhadce vlm_po (lokální VLM_PO_URL/VLM_PO_MODEL)
    ... --bez-cache       přepočítat i páry, které už jednou proběhly
    EVAL_FNUSA_OTISK=<otisk z konce reportu> ...   nový report z cache staršího běhu, i když se mezitím změnil kód

Vstup v --data: <id>_pred.jpg + <id>_po.jpg a vahy.csv (id,datum,jidlo,dieta,receptura,gramy_pred,gramy_po).
  Režim A (doporučený): řádek na složku, gramy čisté (bez nádoby).
            Dvě složky na jednom talíři, které nejde rozdělit: jeden řádek, receptury spojené „ & “
            (např. „*krůtí frikasé se zeleninou D & *těstoviny špecle“) – porovná se součet těch složek.
            Stačí jednoznačný začátek názvu (např. *rizoto); název s čárkou musí být v CSV v uvozovkách.
  Režim B (nouzový): jen celý podnos – jeden řádek s receptura = PODNOS, gramy celého jídla bez nádob.
               Pak se porovnává jen součet (zbylá hmotnost a snědené kJ podnosu).
Syntetika (sloupec synteticke=1) má gramy v % porce; řádky simulovano=0 (obaly, vždy 100 %) se vyřadí.

Výstup: runs/eval_fnusa_<čas>.md (report), .csv (řádek na složku), korekce_fnusa_<čas>.json (korekce, pokud se vyplatí).
Výsledky pipeline se ukládají do runs/eval_fnusa_cache/ (klíč = obsah fotek + složky + kód app/vision),
takže opakované spuštění po přidání pár nových párů přepočítá jen ty nové.

Odhadce je zaměnitelná funkce (fotky + složky -> app.vision.intake.LeftoverEstimate na složku); kontext jídla,
korekce a výpočet kJ jsou vrstvy kolem něj. Hlavní metrika: chyba zbylého podílu po složkách v p. b. porce a v gramech.

Korekce zkreslení: po formě (tekute, sypke, …) lineární nebo izotonická funkce zbylo_odhad -> zbylo_váha.
Počítá se a ukazuje vždy (leave-one-out po podnosech, jen forma s n ≥ 5 a jen když LOO chyba klesne), ale
neaplikuje se (rozhodnutí 28. 11.: vlastních párů < 5); --aplikuj-korekci ji označí jako platnou.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Sequence

from app.vision import intake
from app.vision.intake import LeftoverEstimate

KOREN = Path(__file__).resolve().parents[1]
SLOUPCE = ["id", "datum", "jidlo", "dieta", "receptura", "gramy_pred", "gramy_po"]
PODNOS = "podnos"  # receptura pro režim B (váží se jen celý podnos)
SKUPINA = " & "  # „*krůtí frikasé se zeleninou D & *těstoviny špecle“ = dvě složky jednoho talíře vážené dohromady
JIDELNICEK = KOREN / "hack-jak-brno-kolik-toho-pacient-snedl" / "nutricni-hodnoty-receptury-doplnene.csv"
# štítek dieta 9 nese dvě jídla; na štítku je to první z nich
JIDLO_NA_STITKU = {"Př": "Sn", "V2": "Ve"}
MIN_N_KOREKCE = 5
# Režim B bez normované gramáže z kontextu: hrubá váha složky podle formy (g), jen pro rozdělení hmotnosti podnosu.
GRAMY_PODLE_FORMY = {"tekute": 250.0, "sypke": 220.0, "kase": 180.0, "kusy": 150.0, "platek": 90.0, "celek": 130.0}
FORMY_NAZVY = {"tekute": "tekuté", "sypke": "sypké", "kase": "kaše/omáčka", "kusy": "kusy", "platek": "plátek", "celek": "celek",
               "skupina": "skupina (víc složek)"}


# ---------------------------------------------------------------- data


@dataclass
class Radek:
    id: str
    datum: str
    jidlo: str
    dieta: str
    receptura: str
    gramy_pred: float
    gramy_po: float
    synteticke: bool = False

    @property
    def zbylo(self) -> float:
        return min(1.0, self.gramy_po / self.gramy_pred)


@dataclass
class Polozka:
    """Jedna vážená složka: pravda z váhy, odhad pipeline (None = pipeline neurčila)."""
    id: str
    receptura: str
    forma: str
    zbylo_vaha: float
    zbylo_odhad: float | None
    gramy_pred: float
    kj: float
    bilkoviny_g: float
    metoda: str = ""
    jistota: str = ""
    lo: float | None = None  # interval zbylého podílu od odhadce
    hi: float | None = None
    gramy_norma: float | None = None  # normovaná porce z kontextu jídla (nejistá; jen pro srovnání)


@dataclass
class Podnos:
    """Režim B: celý podnos zvážený jako celek."""
    id: str
    gramy_pred: float
    gramy_po: float
    zbylo_odhad: float | None  # hmotnostně vážený průměr přes složky
    kj_porce: float
    kj_snedeno_odhad: float | None
    pokryti: float  # podíl gramáže, kterou pipeline určila


@dataclass
class VysledekParu:
    id: str
    sekundy: float
    z_cache: bool
    chyba: str = ""
    polozky: list[Polozka] = field(default_factory=list)
    podnos: Podnos | None = None
    odhadce: str = "pipeline"


def cislo(s: str | None) -> float | None:
    if s is None:
        return None
    try:
        return float(s.strip().replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


def norm(nazev: str) -> str:
    return re.sub(r"\s+", " ", nazev.strip().lstrip("*").strip().lower())


def nacti_vahy(soubor: Path, hlaseni: list[str]) -> dict[str, list[Radek]]:
    """Řádky po podnosech. Vadné řádky se přeskočí s hláškou, nic nepadá."""
    if not soubor.exists():
        hlaseni.append(f"CHYBA: {soubor} neexistuje (šablona: training/templates/vahy.csv)")
        return {}
    try:
        with soubor.open(encoding="utf-8-sig", newline="") as fh:
            rd = csv.DictReader(fh)
            hlavicka = rd.fieldnames or []
            radky = list(rd)
    except (UnicodeDecodeError, csv.Error) as e:
        hlaseni.append(f"CHYBA: {soubor.name} nejde přečíst ({e}); ulož ho jako CSV v UTF-8 s čárkami")
        return {}
    chybi = [c for c in SLOUPCE if c not in hlavicka]
    if chybi:
        oddelovac = " (vypadá to na středníky – ulož s čárkami)" if hlavicka and ";" in hlavicka[0] else ""
        hlaseni.append(f"CHYBA: {soubor.name}: chybí sloupce {', '.join(chybi)}{oddelovac}")
        return {}
    out: dict[str, list[Radek]] = defaultdict(list)
    vyrazeno_sim = 0
    for n, r in enumerate(radky, start=2):
        kde = f"{soubor.name} ř. {n} ({r.get('id', '')}, {(r.get('receptura') or '')[:30]})"
        if not (r.get("id") or "").strip():
            if any((v or "").strip() for v in r.values()):
                hlaseni.append(f"PŘESKOČENO {kde}: prázdné id")
            continue
        if (r.get("simulovano") or "").strip() == "0":
            vyrazeno_sim += 1
            continue
        gp, go = cislo(r["gramy_pred"]), cislo(r["gramy_po"])
        if gp is None or gp <= 0:
            hlaseni.append(f"PŘESKOČENO {kde}: gramy_pred musí být kladné číslo, je '{r['gramy_pred']}'")
            continue
        if go is None or go < 0:
            hlaseni.append(f"PŘESKOČENO {kde}: gramy_po musí být číslo ≥ 0, je '{r['gramy_po']}'")
            continue
        if go > gp * 1.05:
            hlaseni.append(f"POZOR {kde}: zbylo víc, než bylo ({go:g} > {gp:g}) – bere se jako 100 % (prohozené sloupce? tára?)")
        out[r["id"].strip()].append(Radek(
            r["id"].strip(), r["datum"].strip(), r["jidlo"].strip(), r["dieta"].strip(), r["receptura"].strip(),
            gp, go, (r.get("synteticke") or "0").strip() == "1"))
    if vyrazeno_sim:
        hlaseni.append(f"INFO: vyřazeno {vyrazeno_sim} řádků simulovano=0 (obaly, vždy 100 %)")
    return dict(out)


# ---------------------------------------------------------------- kontext jídla a výživa (přepínatelné)


def _attr(o: Any, *jmena: str, default: Any = None) -> Any:
    for j in jmena:
        if hasattr(o, j):
            return getattr(o, j)
    return default


def recept(c: Any) -> str:
    return str(_attr(c, "recipe", "receptura", default=""))


def forma(c: Any) -> str:
    return str(_attr(c, "form", "forma", default="?"))


def kontext_jidla(datum: str, jidlo: str, dieta: str) -> list[Any]:
    """Složky na podnosu v typu, který bere pipeline.analyze (menu.Component)."""
    from app.vision import menu
    return list(menu.components(datum, jidlo, dieta))


def obohaceni(datum: str, jidlo: str, dieta: str) -> dict[str, Any]:
    """norm(receptura) -> menu.MealComponent (kJ a bílkoviny podle kuchyně, gramy_norma) z menu.meal_context.
    Když kontext ještě není nebo selže, {} a počítá se z menu.Component / přímo z jídelníčku."""
    try:
        from app.vision import menu
        if not hasattr(menu, "meal_context"):
            return {}
        return {norm(str(m.receptura)): m for m in menu.meal_context(datum, jidlo, dieta)}
    except Exception:  # noqa: BLE001 – obohacení je volitelné
        return {}


_JID_CACHE: dict[tuple[str, str], tuple[float, float]] | None = None


def vyziva_z_jidelnicku(datum: str, dieta: str, receptura: str) -> tuple[float, float] | None:
    """kJ a bílkoviny porce přímo z nutricni-hodnoty-receptury-doplnene.csv (sloupce _vysledek)."""
    global _JID_CACHE
    if _JID_CACHE is None:
        _JID_CACHE = {}
        if JIDELNICEK.exists():
            with JIDELNICEK.open(encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    k = (f"{r['datum']}|{r['dieta']}", norm(r["receptura"]))
                    _JID_CACHE[k] = (cislo(r["energie_kj_vysledek"]) or 0.0, cislo(r["bilkoviny_g_vysledek"]) or 0.0)
    d = {"2": "4"}.get(dieta, dieta)
    return _JID_CACHE.get((f"{datum}|{d}", norm(receptura)))


def vyziva(c: Any, datum: str, dieta: str, extra: dict[str, Any] | None = None) -> tuple[float, float]:
    """(kJ, bílkoviny g) celé porce: meal_context (extra), jinak složka pipeline, jinak přímo jídelníček (_vysledek)."""
    m = (extra or {}).get(norm(recept(c)))
    if m is not None and _attr(m, "kj") is not None and _attr(m, "bilkoviny_g") is not None:
        return float(m.kj), float(m.bilkoviny_g)
    kj, b = _attr(c, "energy_kj", "kj"), _attr(c, "protein_g", "bilkoviny_g")
    if kj is None or b is None:
        z = vyziva_z_jidelnicku(datum, dieta, recept(c)) or (0.0, 0.0)
        kj, b = (z[0] if kj is None else kj), (z[1] if b is None else b)
    return float(kj), float(b)


def gramy_slozky(c: Any, extra: dict[str, Any] | None = None) -> float:
    """Normovaná gramáž (jen pro vážení skupin a režimu PODNOS): meal_context, jinak hrubě podle formy."""
    for o in ((extra or {}).get(norm(recept(c))), c):
        g = _attr(o, "gramy_norma") if o is not None else None
        if g:
            return float(g)
    return GRAMY_PODLE_FORMY.get(forma(c), 150.0)


def gramy_normy(c: Any, extra: dict[str, Any] | None = None) -> float | None:
    """Normovaná porce v g z kontextu jídla (meal_context), None když není."""
    for o in ((extra or {}).get(norm(recept(c))), c):
        g = _attr(o, "gramy_norma") if o is not None else None
        if g:
            return float(g)
    return None


def jidlo_na_stitku(radky: Sequence[Radek]) -> str:
    jidla = [r.jidlo for r in radky]
    for j in jidla:
        if j not in JIDLO_NA_STITKU:
            return j
    return JIDLO_NA_STITKU.get(jidla[0], jidla[0])


# ---------------------------------------------------------------- spárování vah a odhadů (bez modelů)


def sparuj(id_: str, radky: Sequence[Radek], comps: Sequence[Any], zbylo: Sequence[float | None],
           metody: Sequence[str], jistoty: Sequence[str], hlaseni: list[str],
           extra: dict[str, Any] | None = None,
           meze: Sequence[tuple[float | None, float | None]] | None = None) -> tuple[list[Polozka], Podnos | None]:
    """Vážené řádky ↔ složky kontextu (podle názvu receptury, duplicitní názvy v pořadí)."""
    r0 = radky[0]
    podnos_r = [r for r in radky if norm(r.receptura) == PODNOS]
    slozky_r = [r for r in radky if norm(r.receptura) != PODNOS]
    if podnos_r and slozky_r:
        hlaseni.append(f"POZOR {id_}: řádek PODNOS i řádky složek – použijí se složky, PODNOS se ignoruje")
        podnos_r = []
    if podnos_r:
        gp = sum(r.gramy_pred for r in podnos_r)
        go = sum(r.gramy_po for r in podnos_r)
        vahy_g, zb_g, kj_por, kj_sn = 0.0, 0.0, 0.0, 0.0
        urceno_g = 0.0
        for c, z in zip(comps, zbylo):
            g = gramy_slozky(c, extra)
            kj, _ = vyziva(c, r0.datum, r0.dieta, extra)
            vahy_g += g
            kj_por += kj
            if z is not None:
                urceno_g += g
                zb_g += z * g
                kj_sn += (1 - z) * kj
        if urceno_g == 0:
            return [], Podnos(id_, gp, go, None, kj_por, None, 0.0)
        # neurčené složky: stejný podíl jako průměr určených (jen pro součet)
        zb = zb_g / urceno_g
        kj_neurc = sum(vyziva(c, r0.datum, r0.dieta, extra)[0] for c, z in zip(comps, zbylo) if z is None)
        return [], Podnos(id_, gp, go, zb, kj_por, kj_sn + (1 - zb) * kj_neurc, urceno_g / vahy_g if vahy_g else 0.0)

    volne = list(range(len(comps)))

    def najdi(nazev: str) -> int | None:
        """Přesný název, jinak jednoznačný začátek názvu (např. `*rizoto` pro rizoto s čárkami v názvu)."""
        n = norm(nazev)
        j = next((j for j in volne if norm(recept(comps[j])) == n), None)
        if j is None and len(n) >= 4:
            kand = [j for j in volne if norm(recept(comps[j])).startswith(n)]
            j = kand[0] if len(kand) == 1 else None
        if j is not None:
            volne.remove(j)
        return j

    out: list[Polozka] = []
    for r in slozky_r:
        casti = [s for s in r.receptura.split(SKUPINA) if s.strip()]
        idx = [najdi(s) for s in casti]
        if not idx or any(j is None for j in idx):
            for j in idx:
                if j is not None:
                    volne.append(j)
            hlaseni.append(f"POZOR {id_}: receptura „{r.receptura}“ není v kontextu jídla {r.datum}/{r.jidlo}/dieta {r.dieta}"
                           " – pipeline ji neodhaduje (přesný název podle jídelníčku? název s čárkou v uvozovkách?)")
            z = vyziva_z_jidelnicku(r.datum, r.dieta, r.receptura) or (0.0, 0.0)
            out.append(Polozka(id_, r.receptura, "?", r.zbylo, None, r.gramy_pred, z[0], z[1], "mimo_kontext", "neurceno"))
            continue
        js = [j for j in idx if j is not None]
        if len(js) == 1:
            j = js[0]
            c = comps[j]
            kj, b = vyziva(c, r.datum, r.dieta, extra)
            lo, hi = meze[j] if meze is not None else (None, None)
            out.append(Polozka(id_, recept(c), forma(c), r.zbylo, zbylo[j], r.gramy_pred, kj, b, metody[j], jistoty[j], lo, hi,
                               gramy_normy(c, extra)))
            continue
        # skupina (dvě složky na jednom talíři vážené dohromady): odhad = hmotnostní průměr určených složek
        g = {j: gramy_slozky(comps[j], extra) for j in js}
        urc = [j for j in js if zbylo[j] is not None]
        odhad = sum(zbylo[j] * g[j] for j in urc) / sum(g[j] for j in urc) if urc else None  # type: ignore[operator]
        nut = [vyziva(comps[j], r.datum, r.dieta, extra) for j in js]
        out.append(Polozka(id_, SKUPINA.join(recept(comps[j]) for j in js), "skupina", r.zbylo, odhad, r.gramy_pred,
                           sum(x[0] for x in nut), sum(x[1] for x in nut), "+".join(metody[j] for j in js),
                           "nizka" if len(urc) < len(js) else "ok", None, None,
                           sum(gn) if all(gn := [gramy_normy(comps[j], extra) or 0.0 for j in js]) else None))
    return out, None


# ---------------------------------------------------------------- metriky (bez modelů)


def _prumer(xs: Iterable[float]) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def konstanta_loo(polozky: Sequence[Polozka]) -> list[float]:
    """Konstantní odhad pro každou složku = průměr zbylo z váhy na OSTATNÍCH podnosech."""
    po_id: dict[str, list[float]] = defaultdict(list)
    for p in polozky:
        po_id[p.id].append(p.zbylo_vaha)
    celk_s, celk_n = sum(sum(v) for v in po_id.values()), sum(len(v) for v in po_id.values())
    out = []
    for p in polozky:
        s, n = celk_s - sum(po_id[p.id]), celk_n - len(po_id[p.id])
        out.append(s / n if n else 0.5)
    return out


def snedeno(kj: float, bilkoviny_g: float, zbylo: float) -> tuple[float, float]:
    """Snědené kJ a bílkoviny složky přes app.vision.intake.eaten (jediné místo výpočtu příjmu)."""
    it = intake.eaten([{"kj": kj, "bilkoviny_g": bilkoviny_g}], [zbylo]).items[0]
    return it.kj.point, it.bilkoviny_g.point


def metriky(polozky: Sequence[Polozka], odhad: Sequence[float | None], nahrada: Sequence[float] | None = None) -> dict[str, float]:
    """MAE v p. b. porce, v gramech, chyba snědených kJ a bílkovin na podnos.
    Neurčené složky (None) se do MAE složek nepočítají; do součtu podnosu jde `nahrada` (konstanta), jinak 0,5."""
    assert len(polozky) == len(odhad)
    chyby_pb, chyby_g, chyby_g_norma = [], [], []
    kj_podnos: dict[str, float] = defaultdict(float)
    b_podnos: dict[str, float] = defaultdict(float)
    kj_porce: dict[str, float] = defaultdict(float)
    kj_snedeno: dict[str, float] = defaultdict(float)
    neurceno = 0
    for i, (p, o) in enumerate(zip(polozky, odhad)):
        if o is None:
            neurceno += 1
            o_sum = nahrada[i] if nahrada is not None else 0.5
        else:
            chyby_pb.append(100 * abs(o - p.zbylo_vaha))
            chyby_g.append(abs(o - p.zbylo_vaha) * p.gramy_pred)  # snědeno odhadem = (1 − zbylo) × zvážená porce
            if p.gramy_norma:  # varianta bez váhy před: (1 − zbylo) × norma porce
                chyby_g_norma.append(abs((1 - o) * p.gramy_norma - (1 - p.zbylo_vaha) * p.gramy_pred))
            o_sum = o
        kj_o, b_o = snedeno(p.kj, p.bilkoviny_g, o_sum)
        kj_v, b_v = snedeno(p.kj, p.bilkoviny_g, p.zbylo_vaha)
        kj_podnos[p.id] += kj_o - kj_v
        b_podnos[p.id] += b_o - b_v
        kj_porce[p.id] += p.kj
        kj_snedeno[p.id] += kj_v
    return {
        "n": float(len(polozky)), "neurceno": float(neurceno),
        "mae_pb": _prumer(chyby_pb), "mae_g": _prumer(chyby_g), "mae_g_norma": _prumer(chyby_g_norma),
        "mae_kj_podnos": _prumer(abs(v) for v in kj_podnos.values()),
        "bias_kj_podnos": _prumer(kj_podnos.values()),  # > 0 = pipeline přeceňuje snědené
        "mae_b_podnos": _prumer(abs(v) for v in b_podnos.values()),
        "mae_kj_podnos_rel": 100 * _prumer(abs(kj_podnos[k]) / kj_porce[k] for k in kj_porce if kj_porce[k] > 0),
        "kj_snedeno_prumer": _prumer(kj_snedeno.values()),
        "podnosu": float(len(kj_podnos)),
    }


# ---------------------------------------------------------------- korekce zkreslení


def _clip(x: float) -> float:
    return min(1.0, max(0.0, x))


def fit_linearni(x: Sequence[float], y: Sequence[float]) -> Callable[[float], float]:
    mx, my = _prumer(x), _prumer(y)
    sxx = sum((a - mx) ** 2 for a in x)
    b = sum((a - mx) * (c - my) for a, c in zip(x, y)) / sxx if sxx > 1e-12 else 0.0
    a0 = my - b * mx
    return lambda v: _clip(a0 + b * v)


def _pav(x: Sequence[float], y: Sequence[float]) -> tuple[list[float], list[float]]:
    """Izotonická (neklesající) regrese – pool adjacent violators. Vrací uzly (x, y)."""
    pary = sorted(zip(x, y))
    bloky: list[list[float]] = []  # [součet y, počet, min x, max x]
    for a, c in pary:
        bloky.append([c, 1.0, a, a])
        while len(bloky) > 1 and bloky[-2][0] / bloky[-2][1] > bloky[-1][0] / bloky[-1][1]:
            s, n, _, hi = bloky.pop()
            bloky[-1][0] += s
            bloky[-1][1] += n
            bloky[-1][3] = hi
    xs, ys = [], []
    for s, n, lo, hi in bloky:
        xs += [lo, hi] if hi > lo else [lo]
        ys += [s / n] * (2 if hi > lo else 1)
    return xs, ys


def fit_izotonicka(x: Sequence[float], y: Sequence[float]) -> Callable[[float], float]:
    xs, ys = _pav(x, y)

    def f(v: float) -> float:
        if v <= xs[0]:
            return _clip(ys[0])
        if v >= xs[-1]:
            return _clip(ys[-1])
        for i in range(1, len(xs)):
            if v <= xs[i]:
                a, b = xs[i - 1], xs[i]
                t = 0.0 if b == a else (v - a) / (b - a)
                return _clip(ys[i - 1] + t * (ys[i] - ys[i - 1]))
        return _clip(ys[-1])
    return f


FITY: dict[str, Callable[[Sequence[float], Sequence[float]], Callable[[float], float]]] = {
    "linearni": fit_linearni, "izotonicka": fit_izotonicka,
}


@dataclass
class Korekce:
    forma: str
    n: int
    mae_bez: float  # LOO MAE v p. b. (bez korekce = surový odhad)
    mae: dict[str, float]  # LOO MAE každé metody
    zvoleno: str  # "zadna" | "linearni" | "izotonicka"
    uzly: list[tuple[float, float]] = field(default_factory=list)  # finální funkce na mřížce 0..1 (pro pipeline)


def korekce_loo(polozky: Sequence[Polozka], min_n: int = MIN_N_KOREKCE) -> tuple[list[float | None], list[Korekce]]:
    """Korekce po formách, leave-one-out po podnosech. Vrací LOO-korigované odhady a souhrn po formách.
    Forma se koriguje jen při n ≥ min_n a jen když korekce zlepší LOO MAE; jinak zůstane surový odhad."""
    vysl: list[float | None] = [p.zbylo_odhad for p in polozky]
    souhrn: list[Korekce] = []
    po_forme: dict[str, list[int]] = defaultdict(list)
    for i, p in enumerate(polozky):
        if p.zbylo_odhad is not None:
            po_forme[p.forma].append(i)
    for f, idx in sorted(po_forme.items()):
        n = len(idx)
        bez = _prumer(100 * abs(polozky[i].zbylo_odhad - polozky[i].zbylo_vaha) for i in idx)  # type: ignore[operator]
        if n < min_n:
            souhrn.append(Korekce(f, n, bez, {}, "zadna"))
            continue
        loo: dict[str, dict[int, float]] = {m: {} for m in FITY}
        for i in idx:
            tren = [j for j in idx if polozky[j].id != polozky[i].id]
            if len(tren) < min_n - 1 or len({round(polozky[j].zbylo_odhad or 0, 6) for j in tren}) < 2:
                for m in FITY:
                    loo[m][i] = polozky[i].zbylo_odhad  # type: ignore[assignment]
                continue
            x = [polozky[j].zbylo_odhad for j in tren]
            y = [polozky[j].zbylo_vaha for j in tren]
            for m, fit in FITY.items():
                loo[m][i] = fit(x, y)(polozky[i].zbylo_odhad)  # type: ignore[arg-type]
        mae = {m: _prumer(100 * abs(loo[m][i] - polozky[i].zbylo_vaha) for i in idx) for m in FITY}
        nejlepsi = min(mae, key=lambda m: mae[m])
        zvoleno = nejlepsi if mae[nejlepsi] < bez - 1e-9 else "zadna"
        uzly: list[tuple[float, float]] = []
        if zvoleno != "zadna":
            for i in idx:
                vysl[i] = loo[zvoleno][i]
            fin = FITY[zvoleno]([polozky[j].zbylo_odhad for j in idx], [polozky[j].zbylo_vaha for j in idx])  # type: ignore[misc]
            uzly = [(k / 20, round(fin(k / 20), 4)) for k in range(21)]
        souhrn.append(Korekce(f, n, bez, mae, zvoleno, uzly))
    return vysl, souhrn


# ---------------------------------------------------------------- odhadci (zaměnitelní, společné schéma)
# Každý odhadce: (fotka před, fotka po, složky pipeline) -> list[app.vision.intake.LeftoverEstimate]
# (recipe, fraction_left, lo, hi, confidence, source, note) v pořadí složek. Cache drží LeftoverEstimate.to_dict().
# Kontext jídla, korekce podle formy a výpočet kJ jsou vrstvy kolem odhadce, ne v něm.

Odhad = LeftoverEstimate
Odhadce = Callable[[Path, Path, Sequence[Any]], list[Odhad]]


def _schema(recipe: str, fraction_left: float | None, confidence: str, source: str, note: str = "",
            lo: float | None = None, hi: float | None = None) -> Odhad:
    return LeftoverEstimate(recipe, fraction_left, lo, hi, intake.normalize_confidence(confidence), source, note)


def jako_odhad(o: Any) -> Odhad:
    """LeftoverEstimate z čehokoli, co odhadce vrátí (objekt, slovník ve schématu, Gemini řádek, hints)."""
    if isinstance(o, LeftoverEstimate):
        return o
    d = dict(o)
    for k in ("fraction_left", "lo", "hi"):  # číselný výstup vlastních odhadců (pipeline 1,02 apod.) ořezat do 0..1
        if isinstance(d.get(k), (int, float)):
            d[k] = min(1.0, max(0.0, float(d[k])))
    return LeftoverEstimate.from_dict(d)


def odhadce_pipeline(pred: Path, po: Path, comps: Sequence[Any]) -> list[Odhad]:
    """Lokální pipeline app/vision (kontejnery, SigLIP, LightGBM/plocha, polévka z hladiny). Jen CPU, nic neodesílá."""
    from app.vision import pipeline
    res = pipeline.analyze(pipeline.load_rgb(pred.read_bytes()), pipeline.load_rgb(po.read_bytes()), list(comps))
    if hasattr(pipeline, "to_estimates"):  # vrstva za odhadcem (session Množství): kalibrovaný interval z amount_interval.json
        return [jako_odhad(e) for e in pipeline.to_estimates(res, "vision")]
    return [_schema(r.recipe, r.remaining, r.confidence, "vision", r.method) for r in res.components]


def odhadce_food_r1(pred: Path, po: Path, comps: Sequence[Any]) -> list[Odhad]:
    """Lokální VLM Food-R1 přes OpenAI-kompatibilní endpoint FOOD_R1_URL (výchozí 127.0.0.1). Bez pádu na pipeline."""
    from app.vision import food_r1
    names = [recept(c) for c in comps]
    est = food_r1.estimate(food_r1.load_jpeg(str(pred)), food_r1.load_jpeg(str(po)), names)
    return [_schema(n, est.get(n), "low" if est.get(n) is not None else "unknown", "food_r1") for n in names]


# Varianty hostovaného odhadu: přepínače app/tray/leftovers.py (session Kontext jídel) jako proměnné prostředí,
# nastavené jen po dobu jednoho volání. Varianta = tokeny spojené „+“, např. v2+check.
HOSTED_TOKENY: dict[str, dict[str, str]] = {
    # v1/v2 výslovně bez předkroku pipeline (jako obraz pro Railway, kde app/vision není), i když ho .env zapíná
    "v1": {"LEFTOVER_PROMPT": "v1", "LEFTOVER_PREPROCESS": ""},  # dnešní zadání
    "v2": {"LEFTOVER_PROMPT": "v2", "LEFTOVER_PREPROCESS": ""},  # kontext jídla, pozorování před číslem, každá položka
    # LEFTOVER_HINTS působí jen s LEFTOVER_PREPROCESS=vision (bez něj se měření pipeline vůbec nepočítá; lokální CPU)
    "check": {"LEFTOVER_PREPROCESS": "vision", "LEFTOVER_HINTS": "check"},  # měření pipeline jen jako kontrola po odpovědi
    "hints": {"LEFTOVER_PREPROCESS": "vision", "LEFTOVER_HINTS": "prompt"},  # měření pipeline v zadání
    "crops": {"LEFTOVER_CROPS": "1"},  # výřezy spárovaných nádob
    # v2 tak, jak poběží na Railway: obraz nemá app/vision, _meal_context vrátí None (zadání bez tabulky kontextu jídla)
    "v2-bezkontextu": {"LEFTOVER_PROMPT": "v2", "LEFTOVER_PREPROCESS": ""},
}
BEZ_KONTEXTU = {"v2-bezkontextu"}  # tokeny, u kterých se po dobu volání nahradí leftovers._meal_context funkcí -> None
HOSTED_BACKEND: Any = None  # None = app.tray.leftovers.LlmBackend() (LEFTOVER_MODEL z .env); testy sem dají falešný backend


def varianta_env(varianta: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for t in (x.strip() for x in varianta.split("+")):
        if t not in HOSTED_TOKENY:
            raise ValueError(f"neznámý token varianty „{t}“ (k dispozici: {', '.join(HOSTED_TOKENY)})")
        env.update(HOSTED_TOKENY[t])
    return env


@contextmanager
def docasne_env(env: dict[str, str]) -> Iterator[None]:
    """Nastaví proměnné jen po dobu bloku a pak vrátí původní stav (i chybějící)."""
    puvodni = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        yield
    finally:
        for k, v in puvodni.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def hosted_model() -> str:
    if HOSTED_BACKEND is not None:
        return str(getattr(HOSTED_BACKEND, "name", type(HOSTED_BACKEND).__name__))
    from app import config
    return str(config.LEFTOVER_MODEL)


def hosted_samples() -> int:
    from app import config
    return max(1, int(config.LEFTOVER_SAMPLES))


def odhadce_hosted(pred: Path, po: Path, comps: Sequence[Any], env: dict[str, str] | None = None,
                   bez_kontextu: bool = False) -> list[Odhad]:
    """Hostovaný vision LLM přes app.tray.leftovers.estimate_leftovers – stejný kód jako aplikace (LEFTOVER_MODEL, klíč
    z .env). POSÍLÁ FOTKY VEN – spouští jen uživatel sám s --povolit-hosted. env = přepínače varianty jen na toto volání."""
    from app.tray import leftovers
    recipes = [{"name": recept(c), "energy_kj": float(_attr(c, "energy_kj", "kj", default=0.0)),
                "protein_g": float(_attr(c, "protein_g", "bilkoviny_g", default=0.0)),
                "carbs_g": float(_attr(c, "carbs_g", default=0.0)), "fat_g": float(_attr(c, "fat_g", default=0.0))} for c in comps]
    puvodni_kontext = leftovers._meal_context
    try:
        if bez_kontextu:  # jen po dobu volání, leftovers.py se nemění
            leftovers._meal_context = lambda recipes: None
        with docasne_env(env or {}):
            res = leftovers.estimate_leftovers(pred.read_bytes(), po.read_bytes(), recipes, backend=HOSTED_BACKEND)
    finally:
        leftovers._meal_context = puvodni_kontext
    rows = {int(r["index"]): r for r in res.items}
    out = []
    for i, c in enumerate(comps, 1):
        r = rows.get(i)
        ok = r is not None and r.get("estimated", True)
        out.append(_schema(recept(c), float(r["fraction_left"]) if ok else None, str(r.get("confidence", "low")) if ok else "unknown",
                           f"hosted:{res.model}", str(r.get("note", "")) if r else ""))
    return out


ODHADCI: dict[str, Odhadce] = {"pipeline": odhadce_pipeline, "food_r1": odhadce_food_r1, "hosted": odhadce_hosted}
# Předpona v cache: při změně výstupu odhadce nová verze, aby se staré a nové výsledky nemíchaly (staré soubory zůstanou).
# pipeline-v2 = přes pipeline.to_estimates (kalibrovaný interval); dřívější pipeline_* = bodový odhad bez intervalu.
CACHE_PREDPONA = {"pipeline": "pipeline-v2"}
POSILA_VEN = {"hosted"}


def registruj_hosted_varianty(varianty: Sequence[str]) -> list[str]:
    """--hosted-varianty v1,v2,v2+check -> odhadci „hosted:v1“ …; cache zvlášť pro variantu a model."""
    from functools import partial
    jmena = []
    model = re.sub(r"[^A-Za-z0-9.-]+", "-", hosted_model())
    for v in varianty:
        env = varianta_env(v)
        n = f"hosted:{v}"
        ODHADCI[n] = partial(odhadce_hosted, env=env, bez_kontextu=any(t.strip() in BEZ_KONTEXTU for t in v.split("+")))
        POSILA_VEN.add(n)
        CACHE_PREDPONA[n] = f"hosted-{v}-{model}"
        jmena.append(n)
    return jmena


def prepinace_chybi() -> list[str]:
    """Přepínače variant, které app/tray/leftovers.py v pracovním stromu nečte (podle zdrojového textu)."""
    f = KOREN / "app" / "tray" / "leftovers.py"
    text = f.read_text(encoding="utf-8") if f.exists() else ""
    return sorted({k for env in HOSTED_TOKENY.values() for k in env if k not in text})



# Tvrdý strop skutečných dotazů na hostované API: počítá se každý HTTP požadavek klienta google-genai
# (BaseApiClient._request_once), tedy i opakování v invoke_with_retry, retry klienta a opakovaný dotaz ve v2.
# Stav je v souboru (runs/hosted_dotazy_<den>.json), takže strop platí přes víc běhů téhož dne.
class LimitDotazu(RuntimeError):
    """Strop dotazů vyčerpán – požadavek se neposlal."""


POCITADLO: dict[str, Any] = {"soubor": None, "strop": 0, "odeslano": 0, "log": []}


def _uloz_pocitadlo() -> None:
    if POCITADLO["soubor"] is not None:
        Path(POCITADLO["soubor"]).write_text(json.dumps({"strop": POCITADLO["strop"], "odeslano": POCITADLO["odeslano"],
                                                         "log": POCITADLO["log"]}, ensure_ascii=False, indent=1), encoding="utf-8")


def nainstaluj_pocitadlo(soubor: Path, strop: int, trida: Any = None) -> int:
    """Obalí odeslání jednoho HTTP požadavku; vrací kolik už bylo odesláno (ze souboru). Po stropu LimitDotazu."""
    if trida is None:
        from google.genai import _api_client
        trida = _api_client.BaseApiClient
    data = json.loads(soubor.read_text(encoding="utf-8")) if soubor.exists() else {}
    POCITADLO.update(soubor=soubor, strop=strop, odeslano=int(data.get("odeslano", 0)), log=list(data.get("log", [])))
    soubor.parent.mkdir(parents=True, exist_ok=True)
    _uloz_pocitadlo()
    puvodni = trida._request_once
    if getattr(puvodni, "_pocitadlo", False):
        return int(POCITADLO["odeslano"])

    def obal(self: Any, http_request: Any, *args: Any, **kwargs: Any) -> Any:
        if POCITADLO["odeslano"] >= POCITADLO["strop"]:
            raise LimitDotazu(f"strop {POCITADLO['strop']} skutečných dotazů na hostované API vyčerpán – nic dalšího se neposílá")
        POCITADLO["odeslano"] += 1  # počítá se pokus, i když selže
        url = str(getattr(http_request, "url", "")).split("?")[0]  # bez query (klíč se nikdy nezapisuje)
        POCITADLO["log"].append({"cas": time.strftime("%H:%M:%S"), "url": url[-80:]})
        _uloz_pocitadlo()
        return puvodni(self, http_request, *args, **kwargs)

    obal._pocitadlo = True  # type: ignore[attr-defined]
    trida._request_once = obal
    return int(POCITADLO["odeslano"])


def plan_hosted(odhadci: Sequence[str], n_paru: int, povolit: bool) -> bool:
    """Vypíše počet volání hostovaného modelu; bez --povolit-hosted nic nevolá (False)."""
    hosted = [o for o in odhadci if o in POSILA_VEN]
    if not hosted:
        return True
    try:
        model, vzorky = hosted_model(), hosted_samples()
    except Exception as e:  # noqa: BLE001
        print(f"CHYBA: konfigurace hostovaného modelu nejde načíst ({type(e).__name__})")
        return False
    chybi = prepinace_chybi()
    if chybi and any(o.startswith("hosted:") for o in hosted):
        print(f"POZOR: app/tray/leftovers.py nečte {', '.join(chybi)} – varianty by se nelišily (session Kontext "
              "přepínače teprve vrací do kódu).", flush=True)
    print(f"PLÁN hostovaného modelu {model}: {n_paru} párů × {len(hosted)} variant ({', '.join(hosted)}) × LEFTOVER_SAMPLES "
          f"{vzorky} = nejvýš {n_paru * len(hosted) * vzorky} volání (páry už v cache se nevolají; v2 se při neúplné odpovědi "
          "ptá ještě jednou). Bezplatný klíč Gemini má asi 20 dotazů na model a den – omez --max-paru.", flush=True)
    if POCITADLO["soubor"] is not None:
        print(f"STROP skutečných HTTP dotazů: {POCITADLO['strop']}, dnes už odesláno {POCITADLO['odeslano']} "
              f"({POCITADLO['soubor']}).", flush=True)
    if not povolit:
        print("CHYBA: hostovaný odhad posílá fotky mimo tento počítač. Nic se nevolalo; spusť jen sám, vědomě, s "
              "--povolit-hosted (klíč v .env).")
        return False
    return True


# Výběr párů pro drahé odhadce: nejdřív pokrýt rizikové formy, pak různé zdrojové fotky a informativní (ne 0/100 %) složky.
RIZIKOVE_TAGY = ("polevka", "hromada", "balene", "kusy")


def rizikove_tagy(comps: Sequence[Any]) -> set[str]:
    tagy = set()
    for c in comps:
        f, nadoba = forma(c), str(_attr(c, "container", "nadoba", default=""))
        if re.search(r"polévk|vývar", recept(c).lower()):
            tagy.add("polevka")
        elif nadoba == "box":
            tagy.add("balene")
        elif f in ("sypke", "kase"):
            tagy.add("hromada")
        elif f == "kusy":
            tagy.add("kusy")
        else:
            tagy.add(f)
    return tagy


def vyber_paru(kandidati: Sequence[tuple[str, str, set[str], int]], n: int) -> list[str]:
    """kandidati = (id, zdrojová fotka, tagy, počet informativních složek); vrací nejvýš n id."""
    zbyva = list(kandidati)
    vybrane: list[str] = []
    pokryto: set[str] = set()
    zdroje: set[str] = set()
    while zbyva and len(vybrane) < n:
        nej = max(zbyva, key=lambda k: (len((k[2] & set(RIZIKOVE_TAGY)) - pokryto), k[1] not in zdroje, k[3], -zbyva.index(k)))
        zbyva.remove(nej)
        vybrane.append(nej[0])
        pokryto |= nej[2]
        zdroje.add(nej[1])
    return vybrane




def food_r1_dostupny() -> str:
    """'' = endpoint odpovídá, jinak důvod (aby se nečekalo 10 min na timeout u každého páru)."""
    try:
        import requests

        from app.vision import food_r1
        r = requests.get(f"{food_r1.URL.rstrip('/')}/models", timeout=3)
        return "" if r.status_code < 500 else f"HTTP {r.status_code}"
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}"


def interval(o: Odhad) -> tuple[float | None, float | None]:
    """Interval zbylého podílu podle společného schématu (bez lo/hi: šířka podle jistoty, intake.DEFAULT_HALF_WIDTH)."""
    if o.fraction_left is None:
        return None, None
    iv = o.interval()
    return iv.lo, iv.hi


# ---------------------------------------------------------------- co odhadce viděl při tréninku
# Konvence: vedle souboru vah leží <váhy bez přípony>.trenink.json, např.
#   {"syntetika": true, "syntetika_fotky": ["323529", "353714"], "pozn": "train_amount.py --syntetika, LOPO"}
# syntetika_fotky = zdrojové fotky syntetiky (syn_<foto>_vNN), které byly v tréninku. Bez manifestu se rozhoduje
# podle data: váhy starší než data/fnusa_syntetika/vahy.csv syntetiku vidět nemohly.

SYNTETIKA_VAHY = KOREN / "data" / "fnusa_syntetika" / "vahy.csv"


def zdrojova_fotka(id_: str) -> str | None:
    m = re.match(r"^syn_(.+?)_v\d+$", id_)
    return m.group(1) if m else None


def _vahy_odhadce(odhadce: str) -> Path | None:
    if odhadce == "pipeline":
        try:
            from app.vision import amount
            return Path(amount.MODEL_PATH)
        except Exception:  # noqa: BLE001
            return KOREN / "models" / "amount_lgbm.txt"
    if odhadce == "food_r1":
        return KOREN / "models" / "Food-R1"
    return None


def info_treninku(odhadce: str) -> dict[str, Any]:
    """Soubor vah (cesta, sha1, změněno) a zda odhadce viděl syntetiku: True / False / None (neznámo) + seznam fotek."""
    out: dict[str, Any] = {"vahy": None, "sha": "", "zmeneno": "", "syntetika": None, "fotky": None, "pozn": ""}
    if odhadce == "hosted" or odhadce.startswith("hosted:"):
        out.update(syntetika=False, pozn="cizí hostovaný model, syntetika FNUSA mu nebyla dána")
        return out
    w = _vahy_odhadce(odhadce)
    if w is None or not w.exists():
        out["pozn"] = f"soubor vah {w} nenalezen" if w else "odhadce bez souboru vah"
        return out
    out["vahy"] = str(w.relative_to(KOREN)) if w.is_relative_to(KOREN) else str(w)
    out["zmeneno"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(w.stat().st_mtime))
    if w.is_file():
        out["sha"] = hashlib.sha1(w.read_bytes()).hexdigest()[:12]
    manifest = (w / "trenink.json") if w.is_dir() else w.with_name(w.stem + ".trenink.json")
    if manifest.exists():
        try:
            m = json.loads(manifest.read_text(encoding="utf-8"))
            out["syntetika"] = bool(m.get("syntetika"))
            out["fotky"] = [str(f) for f in m["syntetika_fotky"]] if m.get("syntetika_fotky") is not None else None
            out["pozn"] = f"manifest {manifest.name}" + (f": {m['pozn']}" if m.get("pozn") else "")
        except (ValueError, KeyError, TypeError) as e:
            out["pozn"] = f"manifest {manifest.name} nejde přečíst ({type(e).__name__})"
        return out
    if SYNTETIKA_VAHY.exists() and w.stat().st_mtime < SYNTETIKA_VAHY.stat().st_mtime:
        out.update(syntetika=False, pozn="bez manifestu; váhy jsou starší než syntetická sada, nemohly ji vidět")
    else:
        out["pozn"] = f"bez manifestu ({manifest.name}); váhy nejsou starší než syntetická sada – neznámo"
    return out


def popis_treninku(info: dict[str, Any]) -> str:
    sy = {True: "ANO", False: "ne", None: "neznámo"}[info["syntetika"]]
    vahy = f"`{info['vahy']}` (" + (f"sha1 {info['sha']}, " if info["sha"] else "") + f"změněno {info['zmeneno']})" if info["vahy"] else "–"
    return f"váhy {vahy}; syntetika v tréninku: **{sy}**" + (f" ({info['pozn']})" if info["pozn"] else "")


# ---------------------------------------------------------------- běh (s cache)


@lru_cache(maxsize=1)
def _otisk_kodu() -> str:
    """Otisk app/vision a přepínačů VISION_*/FOOD_R1_*/LEFTOVER_* – počítá se jednou při startu (kód se načte jednou)."""
    if os.environ.get("EVAL_FNUSA_OTISK"):  # znovu vygenerovat report z cache staršího běhu (otisk je na konci jeho reportu)
        return os.environ["EVAL_FNUSA_OTISK"]
    h = hashlib.sha1()
    for f in sorted((KOREN / "app" / "vision").glob("*.py")):
        st = f.stat()
        h.update(f"{f.name}:{st.st_size}:{st.st_mtime_ns}".encode())
    w = _vahy_odhadce("pipeline")
    for f in (w, w.with_name("amount_interval.json") if w is not None else None):  # váhy + kalibrace intervalu
        if f is not None and f.is_file():
            st = f.stat()
            h.update(f"{f.name}:{st.st_size}:{st.st_mtime_ns}".encode())
    for k in sorted(os.environ):
        if k.startswith(("VISION_", "FOOD_R1_", "LEFTOVER_")) and "KEY" not in k:
            h.update(f"{k}={os.environ[k]}".encode())
    return h.hexdigest()[:12]


def spust_odhadce(nazev: str, pred: Path, po: Path, comps: Sequence[Any], cache: Path | None) -> tuple[list[Odhad], float, bool]:
    """Odhady v pořadí comps, sekundy, z_cache."""
    klic = None
    if cache is not None:
        h = hashlib.sha1()
        predpona = CACHE_PREDPONA.get(nazev, nazev)
        h.update(predpona.encode())
        h.update(pred.read_bytes())
        h.update(po.read_bytes())
        h.update("|".join(recept(c) for c in comps).encode())
        h.update(_otisk_kodu().encode())
        if nazev.startswith("hosted"):  # kód aplikace pro hostovaný odhad (leftovers.py a spol.)
            for f in sorted((KOREN / "app" / "tray").glob("*.py")):
                st = f.stat()
                h.update(f"{f.name}:{st.st_size}:{st.st_mtime_ns}".encode())
        klic = cache / f"{predpona}_{h.hexdigest()[:20]}.json"
        if klic.exists():
            d = json.loads(klic.read_text(encoding="utf-8"))
            return [jako_odhad(o) for o in d["odhady"]], float(d["sekundy"]), True
    t = time.perf_counter()
    out = [jako_odhad(o) for o in ODHADCI[nazev](pred, po, comps)]
    dt = time.perf_counter() - t
    if len(out) != len(comps):
        raise ValueError(f"odhadce vrátil {len(out)} odhadů pro {len(comps)} složek")
    if klic is not None:
        klic.parent.mkdir(parents=True, exist_ok=True)
        klic.write_text(json.dumps({"odhady": [o.to_dict() for o in out], "sekundy": dt}, ensure_ascii=False), encoding="utf-8")
    return out, dt, False


def fotka(slozka: Path, id_: str, kdy: str) -> Path | None:
    for pr in (".jpg", ".jpeg", ".JPG", ".JPEG", ".png", ".PNG"):
        f = slozka / f"{id_}_{kdy}{pr}"
        if f.exists():
            return f
    return None


def vyhodnot_par(slozka: Path, id_: str, radky: list[Radek], odhadce: str, cache: Path | None, hlaseni: list[str]) -> VysledekParu:
    fp, fo = fotka(slozka, id_, "pred"), fotka(slozka, id_, "po")
    if fp is None or fo is None:
        chybi = " a ".join(n for n, f in (("PŘED", fp), ("PO", fo)) if f is None)
        return VysledekParu(id_, 0.0, False, f"chybí fotka {chybi} ({id_}_pred.jpg / {id_}_po.jpg)", odhadce=odhadce)
    r0 = radky[0]
    try:
        comps = kontext_jidla(r0.datum, jidlo_na_stitku(radky), r0.dieta)
    except Exception as e:  # noqa: BLE001 – rozbitý kontext nesmí shodit celý běh
        return VysledekParu(id_, 0.0, False, f"kontext jídla selhal: {type(e).__name__}: {e}", odhadce=odhadce)
    if not comps:
        return VysledekParu(id_, 0.0, False, f"jídelníček nezná {r0.datum} / {jidlo_na_stitku(radky)} / dieta {r0.dieta}",
                            odhadce=odhadce)
    try:
        ods, dt, zc = spust_odhadce(odhadce, fp, fo, comps, cache)
    except Exception as e:  # noqa: BLE001
        return VysledekParu(id_, 0.0, False, f"{odhadce} selhal: {type(e).__name__}: "
                            f"{str(e)[:200] if odhadce not in POSILA_VEN else str(e)[:3000]}", odhadce=odhadce)
    polozky, podnos = sparuj(id_, radky, comps, [o.fraction_left for o in ods], [o.note for o in ods],
                             [o.confidence for o in ods], hlaseni,
                             obohaceni(r0.datum, jidlo_na_stitku(radky), r0.dieta), [interval(o) for o in ods])
    return VysledekParu(id_, dt, zc, "", polozky, podnos, odhadce)


# ---------------------------------------------------------------- report


def _f(x: float | None, d: int = 1) -> str:
    return "–" if x is None or x != x else f"{x:.{d}f}".replace(".", ",")


def _pct(x: float | None) -> str:
    return "–" if x is None else _f(100 * x, 0) + " %"


def pokryti_intervalu(pol: Sequence[Polozka]) -> tuple[float, float, int]:
    """Podíl vah uvnitř [lo, hi] odhadce, průměrná šířka intervalu (p. b.), n."""
    s = [p for p in pol if p.lo is not None and p.hi is not None]
    if not s:
        return float("nan"), float("nan"), 0
    uvnitr = sum(1 for p in s if p.lo - 1e-9 <= p.zbylo_vaha <= p.hi + 1e-9)  # type: ignore[operator]
    return 100 * uvnitr / len(s), _prumer(100 * (p.hi - p.lo) for p in s), len(s)  # type: ignore[operator]


def intake_podnosu(pol: Sequence[Polozka]) -> list[tuple[tuple[float, float], intake.Intake]]:
    """Po podnosech: ((kJ, bílkoviny) snědené podle váhy, Intake odhadu z intake.eaten_from_estimates).
    Jen vážené složky; odhad se páruje podle názvu, neurčená složka = nesnězeno s intervalem [0, 1]."""
    po_id: dict[str, list[Polozka]] = defaultdict(list)
    for p in pol:
        po_id[p.id].append(p)
    out = []
    for ps in po_id.values():
        comps = [{"receptura": p.receptura, "kj": p.kj, "bilkoviny_g": p.bilkoviny_g} for p in ps]
        ests = [LeftoverEstimate(p.receptura, p.zbylo_odhad, p.lo, p.hi, p.jistota or "unknown", p.metoda) for p in ps]
        v = intake.eaten(comps, [p.zbylo_vaha for p in ps])
        out.append(((v.kj.point, v.bilkoviny_g.point), intake.eaten_from_estimates(comps, ests)))
    return out


def info_fit(pol: Sequence[Polozka]) -> dict[str, tuple[int, float, float, float]]:
    """Forma -> (n, a, b, MAE po fitu v p. b.) lineárního fitu zbylo_váha ≈ a + b·odhad na VŠECH datech (n ≥ 2).
    Jen informativně: in-sample, při malém n neříká nic o přesnosti korekce."""
    out = {}
    po_forme: dict[str, list[Polozka]] = defaultdict(list)
    for p in pol:
        if p.zbylo_odhad is not None:
            po_forme[p.forma].append(p)
    for f, ps in po_forme.items():
        if len(ps) < 2:
            continue
        x, y = [p.zbylo_odhad for p in ps], [p.zbylo_vaha for p in ps]
        mx, my = _prumer(x), _prumer(y)  # type: ignore[arg-type]
        sxx = sum((a - mx) ** 2 for a in x)  # type: ignore[operator]
        b = sum((a - mx) * (c - my) for a, c in zip(x, y)) / sxx if sxx > 1e-12 else 0.0  # type: ignore[operator]
        a0 = my - b * mx
        out[f] = (len(ps), a0, b, _prumer(100 * abs(_clip(a0 + b * xi) - yi) for xi, yi in zip(x, y)))  # type: ignore[operator]
    return out


def report(slozka: Path, vysledky: dict[str, list[VysledekParu]], hlaseni: Sequence[str], synteticke: bool,
           aplikuj_korekci: bool = False, trenink: dict[str, dict[str, Any]] | None = None
           ) -> tuple[str, dict[str, list[Polozka]], dict[str, list[Korekce]]]:
    jed = "% porce" if synteticke else "g"
    odhadci = list(vysledky)
    pol = {o: [p for v in vysledky[o] for p in v.polozky] for o in odhadci}
    trenink = trenink or {}
    varovani_trenink: list[str] = []
    if synteticke:
        for o in odhadci:
            t = trenink.get(o)
            if not t or not t["syntetika"]:
                continue
            if t["fotky"] is not None:
                videne = set(t["fotky"])
                pred = len(pol[o])
                pol[o] = [p for p in pol[o] if zdrojova_fotka(p.id) not in videne]
                varovani_trenink.append(f"**{o}: syntetiku viděl při tréninku** – vyhodnoceny jen páry ze zdrojových fotek mimo "
                                        f"trénink ({len(pol[o])} z {pred} složek; vynechány fotky {', '.join(sorted(videne))}).")
            else:
                varovani_trenink.append(f"**{o}: syntetiku viděl při tréninku a seznam fotek chybí – jeho čísla níže jsou "
                                        "NEPLATNÁ pro srovnání.**")
    L: list[str] = [f"# Odhad vs. váha – {slozka.name} ({time.strftime('%Y-%m-%d %H:%M')})\n"]
    if synteticke:
        L.append("**SYNTETIKA – generálka, ne důkaz přesnosti.** Pravda je dopočtená z plochy masky, gramy jsou % porce.\n")
    prvni = vysledky[odhadci[0]]
    L.append(f"Párů {len(prvni)}, odhadci: {', '.join(odhadci)}. Hlavní metrika: chyba zbylého podílu po složkách "
             f"(p. b. porce) a v {'% porce' if synteticke else 'gramech'}.\n")
    for o in odhadci:
        ok = [v for v in vysledky[o] if not v.chyba]
        vse = [v.sekundy for v in ok]
        mereno = [v for v in ok if not v.z_cache]
        t = (f"medián {_f(statistics.median(vse))} s, průměr {_f(_prumer(vse))} s, max {_f(max(vse))} s"
             + (f"; první počítaný {_f(mereno[0].sekundy)} s (vč. načtení modelů)" if mereno else "")
             + (f"; z cache {len(vse) - len(mereno)}" if len(mereno) < len(vse) else "")) if vse else "–"
        L.append(f"- **{o}**: vyhodnoceno {len(ok)}/{len(vysledky[o])} párů, {len(pol[o])} složek; čas na pár (CPU {os.cpu_count()} vláken): {t}.")
        if o in trenink:
            L.append(f"  - {popis_treninku(trenink[o])}")
    L.append("")
    if not synteticke and trenink:
        L.append("Skutečné vážené páry: čisté ověření, žádný odhadce je při tréninku neviděl.\n")
    for v in varovani_trenink:
        L.append(v + "\n")

    korekce: dict[str, list[Korekce]] = {}
    kor: dict[str, list[float | None]] = {}
    if any(pol.values()):
        L.append("## Souhrn – složky vážené zvlášť\n")
        L.append(f"| odhadce | MAE zbylo [p. b. porce] | MAE snědeno [{jed}] (× vážená porce) | MAE snědeno [g] (× norma porce) "
                 "| MAE kJ / podnos | MAE kJ [% porce] | zkreslení kJ | MAE bílkoviny g / podnos | neurčeno | pokrytí intervalu zbylo (šířka) |")
        L.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        gn = (lambda m: "–") if synteticke else (lambda m: _f(m["mae_g_norma"]))
        zaklad = next(pol[o] for o in odhadci if pol[o])
        kon = konstanta_loo(zaklad)
        for o in odhadci:
            ps = pol[o]
            if not ps:
                L.append(f"| {o} |" + " – |" * 9)
                continue
            k_o = konstanta_loo(ps)
            kor[o], korekce[o] = korekce_loo(ps)
            pok, sir, npok = pokryti_intervalu(ps)
            for nazev, odh in ((o, [p.zbylo_odhad for p in ps]),
                               (f"{o} + korekce (LOO{'' if aplikuj_korekci else ', NEAPLIKOVÁNO'})", kor[o])):
                m = metriky(ps, odh, k_o)
                ivt = f"{_f(pok, 0)} % ({_f(sir, 0)} p. b.)" if nazev == o and npok else "–"
                L.append(f"| {nazev} | {_f(m['mae_pb'])} | {_f(m['mae_g'])} | {gn(m)} | {_f(m['mae_kj_podnos'], 0)} | {_f(m['mae_kj_podnos_rel'])} "
                         f"| {_f(m['bias_kj_podnos'], 0)} | {_f(m['mae_b_podnos'])} | {int(m['neurceno'])} | {ivt} |")
        for nazev, odh in (("konstanta (průměr ostatních podnosů)", kon), ("„vše snědeno“", [0.0] * len(zaklad)),
                           ("sestra po čtvrtinách (ideální)", [round(p.zbylo_vaha * 4) / 4 for p in zaklad])):
            m = metriky(zaklad, odh)
            L.append(f"| {nazev} | {_f(m['mae_pb'])} | {_f(m['mae_g'])} | {gn(m)} | {_f(m['mae_kj_podnos'], 0)} | {_f(m['mae_kj_podnos_rel'])} "
                     f"| {_f(m['bias_kj_podnos'], 0)} | {_f(m['mae_b_podnos'])} | 0 | – |")
        m0 = metriky(zaklad, kon)
        L.append(f"\nPodnosů {int(m0['podnosu'])}, průměrně snědeno {_f(m0['kj_snedeno_prumer'], 0)} kJ na podnos (z váhy). "
                 "Zkreslení > 0 = odhad přeceňuje snědené. Neurčené složky jdou do součtu podnosu jako konstanta. "
                 "Pokrytí intervalu = kolik vah leží v intervalu odhadce (bez lo/hi: šířka podle jistoty z intake.py, nekalibrováno). "
                 "Snědené gramy odhadem = (1 − zbylo) × zvážená porce před; vedle varianta s normou porce z kontextu jídla "
                 "(nejistá, např. rizoto 417 g v rozsahu 292–542), tj. co by šlo bez vážení před. kJ a bílkoviny přes app.vision.intake.\n")
        L.append("### Příjem podnosu přes intake.eaten_from_estimates (neurčená složka = nesnězeno s intervalem 0–1)\n")
        L.append("| odhadce | podnosů | MAE snědeno kJ | MAE snědeno bílkoviny g | váha v intervalu kJ | průměrná šířka intervalu kJ |")
        L.append("|---|---:|---:|---:|---:|---:|")
        for o in odhadci:
            ip = intake_podnosu(pol[o])
            if not ip:
                continue
            L.append(f"| {o} | {len(ip)} | {_f(_prumer(abs(e.kj.point - v[0]) for v, e in ip), 0)} "
                     f"| {_f(_prumer(abs(e.bilkoviny_g.point - v[1]) for v, e in ip))} "
                     f"| {_f(100 * _prumer(float(e.kj.lo - 1e-6 <= v[0] <= e.kj.hi + 1e-6) for v, e in ip), 0)} % "
                     f"| {_f(_prumer(e.kj.width for _, e in ip), 0)} |")
        L.append("")

        L.append("## Po formách a korekce zkreslení\n")
        L.append(f"Korekce se počítá vždy, ale {'aplikuje se' if aplikuj_korekci else 'NEAPLIKUJE se (výchozí; zapnout --aplikuj-korekci)'}; "
                 f"i pak jen u formy s n ≥ {MIN_N_KOREKCE} a jen když klesne leave-one-out chyba (po podnosech). "
                 "Při menším n jen informativní lineární fit na všech datech (in-sample, nic neslibuje).\n")
        L.append("| odhadce | forma | n | MAE odhad [p. b.] | MAE konstanta [p. b.] | průměr zbylo váha / odhad | korekce (LOO MAE lin. / izot.) | fit váha ≈ a + b·odhad (MAE po fitu) |")
        L.append("|---|---|---:|---:|---:|---:|---|---|")
        for o in odhadci:
            ps = pol[o]
            if not ps:
                continue
            k_o = konstanta_loo(ps)
            sk = {k.forma: k for k in korekce[o]}
            fit = info_fit(ps)
            for f in sorted({p.forma for p in ps}):
                idx = [i for i, p in enumerate(ps) if p.forma == f]
                ii = [i for i in idx if ps[i].zbylo_odhad is not None]
                k = sk.get(f)
                if k is None:
                    kt = "–"
                elif k.n < MIN_N_KOREKCE:
                    kt = f"n < {MIN_N_KOREKCE}"
                else:
                    kt = (({"zadna": "nezlepší", "linearni": "lineární", "izotonicka": "izotonická"}[k.zvoleno])
                          + f" ({_f(k.mae.get('linearni'))} / {_f(k.mae.get('izotonicka'))})")
                ft = "–" if f not in fit else f"{_f(fit[f][1], 2)} + {_f(fit[f][2], 2)}·x ({_f(fit[f][3])}, n={fit[f][0]})"
                L.append(f"| {o} | {FORMY_NAZVY.get(f, f)} | {len(idx)} "
                         f"| {_f(_prumer(100 * abs(ps[i].zbylo_odhad - ps[i].zbylo_vaha) for i in ii))} "  # type: ignore[operator]
                         f"| {_f(_prumer(100 * abs(k_o[i] - ps[i].zbylo_vaha) for i in idx))} "
                         f"| {_f(100 * _prumer(ps[i].zbylo_vaha for i in idx), 0)} / {_f(100 * _prumer(ps[i].zbylo_odhad for i in ii), 0)} % "  # type: ignore[misc]
                         f"| {kt} | {ft} |")
        L.append("")

        L.append("## Po složkách\n")
        L.append(f"Buňka odhadce: zbylo % · snědeno {jed} (× vážená porce) · snědeno g (× norma porce, je-li v kontextu).\n")
        hl = " | ".join(f"{o} zbylo · snědeno" for o in odhadci)
        hk = " | ".join(f"{o} kJ / B g" for o in odhadci)
        L.append(f"| podnos | složka | forma | váha zbylo · snědeno [{jed}] | {hl} | váha snědeno kJ / B g | {hk} |")
        L.append("|---|---|---|---:|" + "---:|" * len(odhadci) + "---:|" + "---:|" * len(odhadci))
        podle = {o: {(p.id, p.receptura, n): p for n, p in _cislovane(pol[o])} for o in odhadci}
        for n, p in _cislovane(zaklad):
            bunky, kj = [], []
            for o in odhadci:
                q = podle[o].get((p.id, p.receptura, n))
                z = None if q is None else q.zbylo_odhad
                gnorm = "" if z is None or synteticke or not p.gramy_norma else f" · {_f((1 - z) * p.gramy_norma, 0)}"
                bunky.append("neurčeno" if z is None else f"{_pct(z)} · {_f((1 - z) * p.gramy_pred, 0)}{gnorm}")
                if z is None:
                    kj.append("–")
                else:
                    ko, bo = snedeno(p.kj, p.bilkoviny_g, z)
                    kj.append(f"{_f(ko, 0)} / {_f(bo)}")
            kv, bv = snedeno(p.kj, p.bilkoviny_g, p.zbylo_vaha)
            L.append(f"| {p.id} | {p.receptura.lstrip('*')[:40]} | {FORMY_NAZVY.get(p.forma, p.forma)} "
                     f"| {_pct(p.zbylo_vaha)} · {_f((1 - p.zbylo_vaha) * p.gramy_pred, 0)} | {' | '.join(bunky)} "
                     f"| {_f(kv, 0)} / {_f(bv)} | {' | '.join(kj)} |")
        L.append("")

    podnosy = {o: [v.podnos for v in vysledky[o] if v.podnos is not None] for o in odhadci}
    if any(podnosy.values()):
        L.append("## Nouzově: podnosy vážené jen jako celek (porovnává se součet)\n")
        L.append("Zbylá hmotnost = Σ zbylo × gramy_norma složky (z kontextu, jinak hrubě podle formy). "
                 "Snědené kJ „z váhy“ předpokládají stejný podíl u všech složek – jen orientačně.\n")
        L.append("| odhadce | podnos | zbylo váha | zbylo odhad | chyba [p. b.] | snědeno kJ „váha“ / odhad | pokrytí odhadem |")
        L.append("|---|---|---:|---:|---:|---:|---:|")
        for o in odhadci:
            for t in podnosy[o]:
                zv = min(1.0, t.gramy_po / t.gramy_pred)
                L.append(f"| {o} | {t.id} | {_pct(zv)} | {'neurčeno' if t.zbylo_odhad is None else _pct(t.zbylo_odhad)} "
                         f"| {'–' if t.zbylo_odhad is None else _f(100 * (t.zbylo_odhad - zv), 0)} "
                         f"| {_f((1 - zv) * t.kj_porce, 0)} / {_f(t.kj_snedeno_odhad, 0)} | {_f(100 * t.pokryti, 0)} % |")
        L.append("")

    chyby = [v for o in odhadci for v in vysledky[o] if v.chyba]
    if chyby or hlaseni:
        L.append("## Hlášení\n")
        for v in chyby:
            L.append(f"- CHYBA {v.odhadce} {v.id}: {v.chyba}")
        for h in dict.fromkeys(hlaseni):
            L.append(f"- {h}")
    return "\n".join(L) + "\n", pol, korekce


def _cislovane(ps: Sequence[Polozka]) -> list[tuple[int, Polozka]]:
    """(pořadí stejné složky v podnosu, položka) – klíč pro spárování řádků mezi odhadci."""
    c: dict[tuple[str, str], int] = defaultdict(int)
    out = []
    for p in ps:
        out.append((c[(p.id, p.receptura)], p))
        c[(p.id, p.receptura)] += 1
    return out


# ---------------------------------------------------------------- kontrolní sada: generované fotky, popisky od oka
# data/fnusa_generovane/: <zdroj>__<varianta>.jpg = fotka PO vytvořená obrazovým modelem, PŘED = originál
# hack-jak-brno-kolik-toho-pacient-snedl/fotky/<zdroj>.jpg; popisky.csv = řádek na složku (požadovaný podíl z názvu
# + odhad od oka + pravidlo). Žádné gramy: měří se pořadí variant, pásma, rozhodnutí ≤ 50 % a pravidla. Nic se tu nekalibruje.

FOTKY_FNUSA = KOREN / "hack-jak-brno-kolik-toho-pacient-snedl" / "fotky"
SLOUPCE_POPISKU = ["soubor", "zdroj", "varianta", "datum", "jidlo", "dieta", "receptura", "slozka", "zbylo_okem"]
PRAVIDLA_SNEDENO = {"ohryzek", "drobky", "maslo_vyskrabane", "obal_prazdny"}  # musí vyjít zbylo ≤ 0,15
PRAVIDLA_NETKNUTO = {"maslo_otevrene_plne", "obal_zavreny"}  # musí vyjít zbylo ≥ 0,70
PRAVIDLA_POPIS = {"ohryzek": "ohryzek = snědeno", "drobky": "drobky = nic nezbylo", "maslo_vyskrabane": "máslo vyškrábané",
                  "obal_prazdny": "prázdný obal šunky", "maslo_otevrene_plne": "máslo otevřené, plné",
                  "obal_zavreny": "šunka v zavřeném obalu"}


@dataclass
class Kontrola:
    soubor: str
    zdroj: str
    varianta: str
    receptura: str
    slozka: str
    pozadovane: float | None
    okem: float
    pravidlo: str
    kj: float
    bilkoviny_g: float
    odhad: dict[str, float | None] = field(default_factory=dict)
    selhal: set[str] = field(default_factory=set)  # odhadci, kteří na této fotce skončili chybou (strop, API…)


def pasmo(z: float | None) -> str | None:
    if z is None:
        return None
    return "≥75" if z >= 0.75 else ("≤25" if z <= 0.25 else "25–75")


def pravidlo_splneno(pravidlo: str, z: float | None) -> bool | None:
    """None = řádek nemá pravidlo."""
    if pravidlo in PRAVIDLA_SNEDENO:
        return z is not None and z <= 0.15
    if pravidlo in PRAVIDLA_NETKNUTO:
        return z is not None and z >= 0.70
    return None


def shoda_poradi(dvojice: Sequence[tuple[float, float | None]], min_rozdil: float = 0.15) -> tuple[float, int]:
    """Varianty jedné složky jednoho podnosu: (popisek, odhad). Páry variant, jejichž popisky se liší aspoň o min_rozdil;
    shoda = odhad je seřadí stejně (remíza odhadu = 0,5, chybějící odhad = 0). Vrací (počet shod, počet párů)."""
    shod, n = 0.0, 0
    for i in range(len(dvojice)):
        for j in range(i + 1, len(dvojice)):
            (ri, oi), (rj, oj) = dvojice[i], dvojice[j]
            if abs(ri - rj) < min_rozdil:
                continue
            n += 1
            if oi is None or oj is None:
                continue
            if abs(oi - oj) < 1e-9:
                shod += 0.5
            elif (oi - oj) * (ri - rj) > 0:
                shod += 1
    return shod, n


def snedeno_podil(rows: Sequence[Kontrola], zbylo: Sequence[float | None]) -> float | None:
    """Snědený podíl energie porce podnosu přes intake.eaten (None, když něco chybí)."""
    if any(z is None for z in zbylo):
        return None
    it = intake.eaten([{"kj": r.kj, "bilkoviny_g": r.bilkoviny_g} for r in rows], list(zbylo))
    return it.podil_porce.point


def nacti_popisky(soubor: Path, hlaseni: list[str]) -> list[dict[str, str]]:
    try:
        with soubor.open(encoding="utf-8-sig", newline="") as fh:
            rd = csv.DictReader(fh)
            radky = list(rd)
            hlav = rd.fieldnames or []
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        hlaseni.append(f"CHYBA: {soubor} nejde přečíst ({type(e).__name__})")
        return []
    chybi = [c for c in SLOUPCE_POPISKU if c not in hlav]
    if chybi:
        hlaseni.append(f"CHYBA: {soubor.name}: chybí sloupce {', '.join(chybi)}")
        return []
    ok = []
    for n, r in enumerate(radky, start=2):
        if cislo(r["zbylo_okem"]) is None:
            hlaseni.append(f"PŘESKOČENO {soubor.name} ř. {n}: zbylo_okem '{r['zbylo_okem']}' není číslo")
            continue
        ok.append(r)
    return ok


def vyhodnot_kontrolu(slozka: Path, odhadci: Sequence[str], cache: Path | None, hlaseni: list[str],
                      limit: int = 0, vyber: Sequence[str] | None = None) -> tuple[list[Kontrola], dict[str, dict[str, float]]]:
    """Řádky s odhady všech odhadců a časy (odhadce -> soubor -> s)."""
    radky = nacti_popisky(slozka / "popisky.csv", hlaseni)
    po_souboru: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in radky:
        po_souboru[r["soubor"]].append(r)
    soubory = [sb for sb in vyber if sb in po_souboru] if vyber else sorted(po_souboru)[: limit or None]
    out: list[Kontrola] = []
    casy: dict[str, dict[str, float]] = {o: {} for o in odhadci}
    for k, sb in enumerate(soubory, 1):
        rr = po_souboru[sb]
        r0 = rr[0]
        pred = next((f for pr in (".jpg", ".jpeg", ".JPG", ".png") if (f := FOTKY_FNUSA / f"{r0['zdroj']}{pr}").exists()), None)
        po = slozka / sb
        if pred is None or not po.exists():
            hlaseni.append(f"CHYBA {sb}: chybí fotka " + ("PŘED (originál ve fotky/)" if pred is None else "PO"))
            continue
        try:
            comps = kontext_jidla(r0["datum"], r0["jidlo"], r0["dieta"])
        except Exception as e:  # noqa: BLE001
            hlaseni.append(f"CHYBA {sb}: kontext jídla selhal ({type(e).__name__})")
            continue
        extra = obohaceni(r0["datum"], r0["jidlo"], r0["dieta"])
        idx = {norm(recept(c)): j for j, c in enumerate(comps)}
        rows = []
        for r in rr:
            j = idx.get(norm(r["receptura"]))
            if j is None:
                hlaseni.append(f"POZOR {sb}: receptura „{r['receptura']}“ není v kontextu jídla – vynechána")
                continue
            kj, b = vyziva(comps[j], r0["datum"], r0["dieta"], extra)
            rows.append((j, Kontrola(sb, r["zdroj"], r["varianta"], recept(comps[j]), r["slozka"], cislo(r.get("zbylo_pozadovane")),
                                     float(cislo(r["zbylo_okem"]) or 0.0), (r.get("pravidlo") or "").strip(), kj, b)))
        for o in odhadci:
            try:
                ods, dt, zc = spust_odhadce(o, pred, po, comps, cache)
            except Exception as e:  # noqa: BLE001
                hlaseni.append(f"CHYBA {o} {sb}: {type(e).__name__}: {str(e)[:150] if o not in POSILA_VEN else str(e)[:3000]}")
                for _, kr in rows:
                    kr.odhad[o] = None
                    kr.selhal.add(o)
                continue
            casy[o][sb] = dt
            for j, kr in rows:
                kr.odhad[o] = ods[j].fraction_left
            print(f"  [{k}/{len(soubory)}] {o} {sb}: {dt:.1f} s" + (" (cache)" if zc else ""), flush=True)
        out += [kr for _, kr in rows]
    return out, casy


def report_kontroly(slozka: Path, rows: Sequence[Kontrola], odhadci: Sequence[str], casy: dict[str, dict[str, float]],
                    hlaseni: Sequence[str], trenink: dict[str, dict[str, Any]]) -> str:
    L = [f"# Kontrolní sada – generované, popisky od oka ({slozka.name}, {time.strftime('%Y-%m-%d %H:%M')})\n",
         "**Fotky PO vytvořil obrazový model, popisky jsou odhad od oka (a požadovaný podíl z názvu, který model nedodržuje "
         "přesně). Žádné gramy: neměří se přesnost proti váze, nic se tu nekalibruje.** Měří se: pořadí variant téhož podnosu "
         "po složkách, shoda pásma (zbylo ≥ 75 % / 25–75 % / ≤ 25 %), rozhodnutí „snědeno ≤ 50 % energie porce“ a pravidla. "
         "Fotky PO mají menší rozlišení než originály PŘED.\n"]
    fotek = len({r.soubor for r in rows})
    L.append(f"Fotek {fotek}, složek {len(rows)}, odhadci: {', '.join(odhadci)}.\n")
    for o in odhadci:
        t = list(casy[o].values())
        L.append(f"- **{o}**: čas na pár medián {_f(statistics.median(t)) if t else '–'} s, průměr {_f(_prumer(t))} s; "
                 f"{popis_treninku(trenink[o])}")
    L.append("")

    skup: dict[tuple[str, str], list[Kontrola]] = defaultdict(list)
    for r in rows:
        skup[(r.zdroj, r.receptura)].append(r)
    podnosy: dict[str, list[Kontrola]] = defaultdict(list)
    for r in rows:
        podnosy[r.soubor].append(r)

    L.append("## Souhrn\n")
    L.append("| odhadce | pořadí variant (shoda párů) | pásmo = od oka | pásmo = požadované | rozhodnutí ≤ 50 % = od oka | pravidla splněna "
             "| MAE vs. od oka [p. b.] (hrubé) | u0: zbylo (má být 100 %) | neurčeno |")
    L.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for o in odhadci:
        shod = n = 0.0
        for g in skup.values():
            s, k = shoda_poradi([(r.okem, r.odhad.get(o)) for r in g])
            shod, n = shod + s, n + k
        urc = [r for r in rows if r.odhad.get(o) is not None]
        p_oko = sum(pasmo(r.odhad[o]) == pasmo(r.okem) for r in urc)
        sp = [r for r in urc if r.pozadovane is not None]
        p_poz = sum(pasmo(r.odhad[o]) == pasmo(r.pozadovane) for r in sp)
        roz_ok = roz_n = 0
        for rr in podnosy.values():
            so, sr = snedeno_podil(rr, [r.odhad.get(o) for r in rr]), snedeno_podil(rr, [r.okem for r in rr])
            if so is not None and sr is not None:
                roz_n += 1
                roz_ok += int((so <= 0.5) == (sr <= 0.5))
        pr = [pravidlo_splneno(r.pravidlo, r.odhad.get(o)) for r in rows if r.pravidlo]
        u0 = [r.odhad[o] for r in urc if r.varianta == "u0"]
        L.append(f"| {o} | {_f(shod, 1)} / {int(n)} ({_f(100 * shod / n if n else float('nan'), 0)} %) "
                 f"| {p_oko} / {len(urc)} | {p_poz} / {len(sp)} | {roz_ok} / {roz_n} | {sum(bool(x) for x in pr)} / {len(pr)} "
                 f"| {_f(_prumer(100 * abs(r.odhad[o] - r.okem) for r in urc))} "  # type: ignore[operator]
                 f"| {_f(100 * _prumer(u0), 0) + ' %' if u0 else '–'} | {len(rows) - len(urc)} |")
    L.append("\nPořadí: páry variant téže složky téhož podnosu, jejichž popisky od oka se liší aspoň o 15 p. b. (u0 = fotka "
             "před, zbylo 100 %). Rozhodnutí: snědený podíl energie porce (přes intake.eaten) ≤ 50 % podle odhadu vs. podle oka.\n")

    L.append("## Pravidla\n")
    L.append("| fotka | složka | pravidlo | od oka | " + " | ".join(odhadci) + " |")
    L.append("|---|---|---|---:|" + "---|" * len(odhadci))
    for r in rows:
        if not r.pravidlo:
            continue
        b = []
        for o in odhadci:
            z, ok = r.odhad.get(o), pravidlo_splneno(r.pravidlo, r.odhad.get(o))
            b.append(("✓ " if ok else "✗ ") + ("neurčeno" if z is None else _pct(z)))
        L.append(f"| {r.soubor} | {r.slozka} | {PRAVIDLA_POPIS.get(r.pravidlo, r.pravidlo)} | {_pct(r.okem)} | {' | '.join(b)} |")
    L.append(f"\nSnědeno (ohryzek, drobky, vyškrábané máslo, prázdný obal): splněno při zbylo ≤ 15 %; netknuto (plné otevřené "
             "máslo, zavřený obal): zbylo ≥ 70 %.\n")

    L.append("## Rozhodnutí „snědeno ≤ 50 % energie porce“ po fotkách\n")
    L.append("| fotka | od oka: snědeno | " + " | ".join(f"{o}: snědeno" for o in odhadci) + " |")
    L.append("|---|---:|" + "---:|" * len(odhadci))
    for sb, rr in sorted(podnosy.items()):
        sr = snedeno_podil(rr, [r.okem for r in rr])
        cells = []
        for o in odhadci:
            so = snedeno_podil(rr, [r.odhad.get(o) for r in rr])
            cells.append("–" if so is None else f"{_pct(so)} {'≤50' if so <= 0.5 else '>50'}"
                         + ("" if sr is None or (so <= 0.5) == (sr <= 0.5) else " ✗"))
        L.append(f"| {sb} | {'–' if sr is None else _pct(sr) + (' ≤50' if sr <= 0.5 else ' >50')} | {' | '.join(cells)} |")
    L.append("")

    L.append("## Po složkách (zbylo)\n")
    L.append("| fotka | složka | požadované | od oka | " + " | ".join(odhadci) + " | poznámka |")
    L.append("|---|---|---:|---:|" + "---:|" * len(odhadci) + "---|")
    for (zdroj, _), g in sorted(skup.items()):
        for r in sorted(g, key=lambda r: -r.okem):
            L.append(f"| {r.soubor} | {r.slozka} | {_pct(r.pozadovane)} | {_pct(r.okem)} | "
                     + " | ".join("neurčeno" if r.odhad.get(o) is None else _pct(r.odhad[o]) for o in odhadci)
                     + f" | {PRAVIDLA_POPIS.get(r.pravidlo, '')} |")
    if hlaseni:
        L.append("\n## Hlášení\n")
        L += [f"- {h}" for h in dict.fromkeys(hlaseni)]
    return "\n".join(L) + "\n"


def vyber_kontroly(slozka: Path, max_paru: int, hlaseni: list[str]) -> list[str]:
    """Výběr fotek kontrolní sady pro --max-paru (rizikové formy, různé zdroje, informativní popisky)."""
    po_souboru: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in nacti_popisky(slozka / "popisky.csv", []):
        po_souboru[r["soubor"]].append(r)
    kand = []
    for sb, rr in sorted(po_souboru.items()):
        r0 = rr[0]
        try:
            comps = kontext_jidla(r0["datum"], r0["jidlo"], r0["dieta"])
        except Exception:  # noqa: BLE001
            comps = []
        jm = {norm(r["receptura"]) for r in rr}
        tagy = rizikove_tagy([c for c in comps if norm(recept(c)) in jm])
        kand.append((sb, r0["zdroj"], tagy, sum(0.15 < (cislo(r["zbylo_okem"]) or 0) < 0.85 for r in rr)))
    return vyber_paru(kand, max_paru)


def souhlasne_pary(rows: Sequence[Kontrola], hosted: Sequence[str], hlaseni: list[str]) -> list[Kontrola]:
    """Hostované varianty se srovnávají jen na fotkách, kde doběhly všechny (nesouměrné srovnání nic neříká)."""
    if not hosted:
        return list(rows)
    vadne = sorted({r.soubor for r in rows if r.selhal & set(hosted)})
    if vadne:
        hlaseni.append(f"VYNECHÁNO {len(vadne)} fotek, kde hostovaný odhad nedoběhl u všech variant (strop/chyba API): "
                       f"{', '.join(vadne)} – srovnání jen na stejných párech")
    return [r for r in rows if r.soubor not in vadne]


def main_kontrola(slozka: Path, odhadci: list[str], cache: Path | None, vystup: Path, limit: int,
                  trenink: dict[str, dict[str, Any]], hlaseni: list[str], max_paru: int = 0, povolit_hosted: bool = False,
                  pary: Sequence[str] = ()) -> int:
    vyber = list(pary) if pary else (vyber_kontroly(slozka, max_paru, hlaseni) if max_paru else None)
    n = len(vyber) if vyber else len({r["soubor"] for r in nacti_popisky(slozka / "popisky.csv", [])}) if not limit else limit
    if vyber:
        print(f"Vybrané fotky ({'--pary' if pary else f'--max-paru {max_paru}'}): {', '.join(vyber)}", flush=True)
    if not plan_hosted(odhadci, n, povolit_hosted):
        return 1
    print(f"{slozka}: KONTROLNÍ SADA (generované, popisky od oka), odhadci {', '.join(odhadci)}", flush=True)
    rows, casy = vyhodnot_kontrolu(slozka, odhadci, cache, hlaseni, limit, vyber)
    if not rows:
        for h in hlaseni:
            print(h)
        print(f"CHYBA: v {slozka / 'popisky.csv'} nejsou použitelné řádky nebo chybí fotky.")
        return 1
    rows = souhlasne_pary(rows, [o for o in odhadci if o in POSILA_VEN], hlaseni)
    text = report_kontroly(slozka, rows, odhadci, casy, hlaseni, trenink) + f"\nKód app/vision {_otisk_kodu()}.\n"
    if POCITADLO["soubor"] is not None:
        text += (f"\nSkutečně odeslané HTTP dotazy na hostované API (dnes, model {hosted_model()}): "
                 f"{POCITADLO['odeslano']} ze stropu {POCITADLO['strop']}.\n")
    vystup.mkdir(parents=True, exist_ok=True)
    zn = time.strftime("%Y%m%d_%H%M%S") + "_generovane"
    (vystup / f"eval_fnusa_{zn}.md").write_text(text, encoding="utf-8")
    with (vystup / f"eval_fnusa_{zn}.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["soubor", "zdroj", "varianta", "receptura", "slozka", "zbylo_pozadovane", "zbylo_okem", "pravidlo",
                    *[f"zbylo_{o}" for o in odhadci]])
        for r in rows:
            w.writerow([r.soubor, r.zdroj, r.varianta, r.receptura, r.slozka, r.pozadovane, r.okem, r.pravidlo,
                        *[r.odhad.get(o) for o in odhadci]])
    print()
    print(text)
    print(f"Report: {vystup / f'eval_fnusa_{zn}.md'}")
    return 0


# ---------------------------------------------------------------- sada „jen fotka po“ (Food Waste BB): vážené zbytky, žádná fotka před
# data/food_waste_bb/data/*.parquet (AI-ServicesBB/food-waste-dataset, CC BY 4.0): 375 fotek, ale jen 16 nezávislých talířů
# (bonid); bere se první fotka každého bonid, metriky po bonid. Párová pipeline se tu nepouští (chybí fotka před), jen odhadci
# „fotka po + složky s výchozími gramy“ s vynuceným schématem intake.ESTIMATE_JSON_SCHEMA.

VLM_PO_URL = os.environ.get("VLM_PO_URL", "http://127.0.0.1:11434/v1")  # OpenAI-kompatibilní endpoint (Ollama, vLLM, llama-server)
VLM_PO_MODEL = os.environ.get("VLM_PO_MODEL", os.environ.get("VLM_MODEL", "qwen2.5vl:3b"))
VLM_PO_TIMEOUT = float(os.environ.get("VLM_PO_TIMEOUT", "600"))
LOKALNI_HOSTE = {"127.0.0.1", "localhost", "::1", "[::1]"}


@dataclass
class TalirPo:
    bonid: int
    gericht: str
    foto: bytes
    slozky: list[dict[str, Any]]  # name, gramy, zbylo_g, kj, bilkoviny_g


def cislo_de(x: Any) -> float:
    """Číslo z parquetu: float, int nebo německý text („1.051,680“, „2,04“)."""
    if x is None:
        return 0.0
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def nacti_food_waste(slozka: Path, hlaseni: list[str]) -> list[TalirPo]:
    """První fotka každého bonid; pravda = Menge_Rückläufer / Gewicht_Teller (gramy, ne Prozent_Rückläufer)."""
    try:
        import polars as pl
    except ImportError:
        hlaseni.append("CHYBA: polars není v .venv")
        return []
    soubory = sorted((slozka / "data").glob("*.parquet")) or sorted(slozka.glob("*.parquet"))
    if not soubory:
        hlaseni.append(f"CHYBA: v {slozka} nejsou *.parquet")
        return []
    cols = ["bonid", "image", "Artikel", "Gewicht_Teller", "Menge_Rückläufer", "Prozent_Rückläufer", "kj_Teller",
            "Eiweiß_Teller", "Gericht"]
    out: list[TalirPo] = []
    videno: set[int] = set()
    nesedi = 0
    for f in soubory:
        try:
            df = pl.read_parquet(f, columns=cols)
        except Exception as e:  # noqa: BLE001
            hlaseni.append(f"CHYBA: {f.name} nejde přečíst ({type(e).__name__}: {str(e)[:100]})")
            continue
        for r in df.iter_rows(named=True):
            if r["bonid"] in videno:
                continue
            videno.add(r["bonid"])
            slozky = []
            for a, g, m, p, k, e in zip(r["Artikel"], r["Gewicht_Teller"], r["Menge_Rückläufer"], r["Prozent_Rückläufer"],
                                        r["kj_Teller"], r["Eiweiß_Teller"]):
                g, m = cislo_de(g), cislo_de(m)
                if g <= 0:
                    continue
                if abs(100 * m / g - cislo_de(p)) > 5:
                    nesedi += 1
                slozky.append({"name": str(a).strip(), "gramy": g, "zbylo_g": min(m, g), "kj": cislo_de(k), "bilkoviny_g": cislo_de(e)})
            img = r["image"] or {}
            if not img.get("bytes") or not slozky:
                hlaseni.append(f"PŘESKOČENO bonid {r['bonid']}: chybí fotka nebo složky")
                continue
            out.append(TalirPo(int(r["bonid"]), str(r["Gericht"] or "").strip(), img["bytes"], slozky))
    if nesedi:
        hlaseni.append(f"INFO: u {nesedi} složek nesedí Prozent_Rückläufer s Menge/Gewicht o víc než 5 p. b.; pravda = gramy")
    return out


def slozky_jako_komponenty(slozky: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Složky talíře jako komponenty pro intake (receptura = jedinečný název; duplicitní název dostane pořadí)."""
    out, videno = [], defaultdict(int)
    for s in slozky:
        videno[s["name"]] += 1
        jm = s["name"] if videno[s["name"]] == 1 else f"{s['name']} ({videno[s['name']]})"
        out.append({"receptura": jm, "kj": s["kj"], "bilkoviny_g": s["bilkoviny_g"], "gramy_norma": s["gramy"]})
    return out


def prompt_po(slozky: Sequence[dict[str, Any]]) -> str:
    comps = slozky_jako_komponenty(slozky)
    radky = "\n".join(f"- {intake.item_key(c)}: served {c['gramy_norma']:.0f} g" for c in comps)
    return ("The photo shows a plate AFTER the meal (there is no photo from before). The plate was served with these "
            f"items and weights:\n{radky}\n\nUse the served weights to judge how big the full portion of each item "
            "would look. For EVERY item fill items[<name>]: seen_after = what of it is visible now (a few words), then "
            "fraction_left = share of the served amount still on the plate on the scale 0, 0.1, ..., 1 (1 = untouched, "
            "0 = nothing left, sauce smeared on the plate is not food left, an item not visible at all was eaten), "
            "or unknown if it cannot be judged; confidence high/medium/low. Answer only with the JSON object.")


def _hosted_povolen(url: str, povolit: bool) -> bool:
    from urllib.parse import urlparse
    return (urlparse(url).hostname or "") in LOKALNI_HOSTE or povolit


def odhad_z_odpovedi(slozky: Sequence[dict[str, Any]], ask: Callable[[], Any], source: str) -> list[LeftoverEstimate]:
    """Odpověď ověří intake.parse_estimates proti intake.estimate_schema_for; mimo schéma = jednou znovu, pak unknown."""
    ests, _ = intake.ask_validated(slozky_jako_komponenty(slozky), ask, source, retries=1)
    return ests


def odhadce_vlm_po(foto: bytes, slozky: Sequence[dict[str, Any]]) -> list[LeftoverEstimate]:
    """VLM přes OpenAI-kompatibilní chat/completions se schématem intake.estimate_schema_for (vynucené response_format)."""
    import base64

    import requests
    schema = intake.estimate_schema_for(slozky_jako_komponenty(slozky))
    body = {"model": VLM_PO_MODEL, "temperature": 0,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(foto).decode()}},
                {"type": "text", "text": prompt_po(slozky)}]}],
            **intake.openai_request(schema, "plate_leftovers")}
    key = os.environ.get("VLM_PO_API_KEY", "")

    def ask() -> str:
        r = requests.post(f"{VLM_PO_URL.rstrip('/')}/chat/completions", json=body, timeout=VLM_PO_TIMEOUT,
                          headers={"Authorization": f"Bearer {key}"} if key else {})
        r.raise_for_status()
        return str(r.json()["choices"][0]["message"]["content"] or "")
    return odhad_z_odpovedi(slozky, ask, f"vlm_po:{VLM_PO_MODEL}")


ODHADCI_PO: dict[str, Callable[[bytes, Sequence[dict[str, Any]]], list[LeftoverEstimate]]] = {"vlm_po": odhadce_vlm_po}


def endpoint_po_dostupny() -> str:
    try:
        import requests
        r = requests.get(f"{VLM_PO_URL.rstrip('/')}/models", timeout=3)
        if r.status_code >= 400:
            return f"HTTP {r.status_code}"
        ids = [m.get("id") for m in r.json().get("data", [])]
        return "" if not ids or VLM_PO_MODEL in ids else f"model {VLM_PO_MODEL} na endpointu není"
    except Exception as e:  # noqa: BLE001
        return type(e).__name__


def metriky_po(talire: Sequence[TalirPo], odhady: dict[int, list[float | None]]) -> dict[str, float]:
    """Po bonid: MAE zbylo [p. b.] (průměr talířových průměrů), MAE vrácených gramů na talíř, MAE snědených kJ
    na talíř (přes intake.eaten). Neurčená složka: do talířových součtů jako 1,0 (konvence intake), do MAE složek ne."""
    pb, g_tal, kj_tal, nurc = [], [], [], 0
    for t in talire:
        o = odhady.get(t.bonid)
        if o is None:
            continue
        chyby = [abs(z - s["zbylo_g"] / s["gramy"]) for s, z in zip(t.slozky, o) if z is not None]
        nurc += sum(z is None for z in o)
        if chyby:
            pb.append(100 * _prumer(chyby))
        zz = [1.0 if z is None else z for z in o]
        g_tal.append(abs(sum(z * s["gramy"] for s, z in zip(t.slozky, zz)) - sum(s["zbylo_g"] for s in t.slozky)))
        comps = [{"kj": s["kj"], "bilkoviny_g": s["bilkoviny_g"]} for s in t.slozky]
        kj_tal.append(abs(intake.eaten(comps, zz).kj.point - intake.eaten(comps, [s["zbylo_g"] / s["gramy"] for s in t.slozky]).kj.point))
    return {"n": float(len(g_tal)), "mae_pb": _prumer(pb), "mae_g_talir": _prumer(g_tal), "mae_kj_talir": _prumer(kj_tal),
            "neurceno": float(nurc)}


def main_jen_po(slozka: Path, odhadci: list[str], cache: Path | None, vystup: Path, limit: int, povolit_hosted: bool,
                hlaseni: list[str]) -> int:
    talire = nacti_food_waste(slozka, hlaseni)[: limit or None]
    if not talire:
        for h in hlaseni:
            print(h)
        return 1
    print(f"{slozka}: JEN FOTKA PO, {len(talire)} talířů (bonid), odhadci {', '.join(odhadci)}", flush=True)
    odhady: dict[str, dict[int, list[float | None]]] = {}
    casy: dict[str, list[float]] = {}
    for o in odhadci:
        odhady[o], casy[o] = {}, []
        for k, t in enumerate(talire, 1):
            klic = None
            if cache is not None:
                h = hashlib.sha1(f"{o}|{VLM_PO_URL}|{VLM_PO_MODEL}|{prompt_po(t.slozky)}".encode() + t.foto).hexdigest()[:20]
                klic = cache / f"po_{o}_{h}.json"
            if klic is not None and klic.exists():
                d = json.loads(klic.read_text(encoding="utf-8"))
                ests, dt, zc = [jako_odhad(x) for x in d["odhady"]], float(d["sekundy"]), True
            else:
                t0 = time.perf_counter()
                try:
                    ests = ODHADCI_PO[o](t.foto, t.slozky)
                except Exception as e:  # noqa: BLE001
                    hlaseni.append(f"CHYBA {o} bonid {t.bonid}: {type(e).__name__}: {str(e)[:150]}")
                    print(f"  [{k}/{len(talire)}] {o} {t.bonid}: CHYBA {type(e).__name__}", flush=True)
                    continue
                dt, zc = time.perf_counter() - t0, False
                if klic is not None:
                    klic.parent.mkdir(parents=True, exist_ok=True)
                    klic.write_text(json.dumps({"odhady": [e.to_dict() for e in ests], "sekundy": dt}, ensure_ascii=False), encoding="utf-8")
            odhady[o][t.bonid] = [e.fraction_left for e in ests]
            casy[o].append(dt)
            print(f"  [{k}/{len(talire)}] {o} {t.bonid}: {dt:.1f} s" + (" (cache)" if zc else ""), flush=True)
    # konstanta: průměr zbylého podílu na ostatních talířích (LOO po bonid)
    prumery = {t.bonid: [s["zbylo_g"] / s["gramy"] for s in t.slozky] for t in talire}
    kon = {t.bonid: [_prumer(x for b, v in prumery.items() if b != t.bonid for x in v)] * len(t.slozky) for t in talire}
    vse = {t.bonid: [0.0] * len(t.slozky) for t in talire}

    L = [f"# Jen fotka po – Food Waste BB ({time.strftime('%Y-%m-%d %H:%M')})\n",
         f"**n = {len(talire)} nezávislých talířů (bonid)**, první fotka každého, {sum(len(t.slozky) for t in talire)} vážených složek. "
         "Bez fotky před, jiná kuchyně (Německo): ukazuje jen, jak odhadce zvládá „fotka po + výchozí gramy“, ne FNUSA. "
         "Pravda = vrácené gramy / gramy na talíři. Párová pipeline se tu nepouští.\n"]
    for o in odhadci:
        t = casy[o]
        L.append(f"- **{o}**: endpoint `{VLM_PO_URL}`, model `{VLM_PO_MODEL}`; čas na talíř medián "
                 f"{_f(statistics.median(t)) if t else '–'} s; syntetika FNUSA v tréninku: ne (cizí model).")
    L.append("\n| odhadce | talířů | MAE zbylo [p. b.] (po bonid) | MAE vrácené g / talíř | MAE snědené kJ / talíř | neurčeno složek |")
    L.append("|---|---:|---:|---:|---:|---:|")
    for nazev, od in [*((o, odhady[o]) for o in odhadci), ("konstanta (průměr ostatních talířů)", kon), ("„vše snědeno“", vse)]:
        m = metriky_po(talire, od)
        L.append(f"| {nazev} | {int(m['n'])} | {_f(m['mae_pb'])} | {_f(m['mae_g_talir'], 0)} | {_f(m['mae_kj_talir'], 0)} | {int(m['neurceno'])} |")
    L.append("\n## Po talířích\n")
    L.append("| bonid | jídlo | složka | servírováno g | vráceno g | zbylo váha | " + " | ".join(odhadci) + " |")
    L.append("|---|---|---|---:|---:|---:|" + "---:|" * len(odhadci))
    for t in talire:
        for k, s in enumerate(t.slozky):
            cells = []
            for o in odhadci:
                v = odhady[o].get(t.bonid)
                cells.append("–" if v is None else ("neurčeno" if v[k] is None else _pct(v[k])))
            L.append(f"| {t.bonid} | {t.gericht[:40] if k == 0 else ''} | {s['name']} | {_f(s['gramy'], 0)} | {_f(s['zbylo_g'], 0)} "
                     f"| {_pct(s['zbylo_g'] / s['gramy'])} | {' | '.join(cells)} |")
    if hlaseni:
        L.append("\n## Hlášení\n")
        L += [f"- {h}" for h in dict.fromkeys(hlaseni)]
    text = "\n".join(L) + "\n"
    vystup.mkdir(parents=True, exist_ok=True)
    zn = time.strftime("%Y%m%d_%H%M%S") + "_jen_po"
    (vystup / f"eval_fnusa_{zn}.md").write_text(text, encoding="utf-8")
    print()
    print(text)
    print(f"Report: {vystup / f'eval_fnusa_{zn}.md'}")
    return 0 if any(odhady[o] for o in odhadci) else 1


# ---------------------------------------------------------------- main


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=KOREN / "data" / "fnusa", help="složka s páry a vahy.csv (výchozí data/fnusa)")
    ap.add_argument("--odhadce", "--estimator", default="",
                    help=f"čárkami oddělení odhadci vedle sebe: {', '.join(ODHADCI)} (výchozí pipeline); "
                         f"sada jen fotka po: {', '.join(ODHADCI_PO)} (výchozí vlm_po)")
    ap.add_argument("--povolit-hosted", action="store_true",
                    help="povolí odhadce hosted: POŠLE FOTKY do hostovaného modelu (LEFTOVER_MODEL, klíč z .env)")
    ap.add_argument("--aplikuj-korekci", action="store_true", help="v korekčních sloupcích/JSON brát korekci jako platnou")
    ap.add_argument("--hosted-varianty", default="",
                    help="varianty hostovaného odhadu vedle sebe, např. v1,v2,v2+check,v2+crops (tokeny: "
                         + ", ".join(HOSTED_TOKENY) + "); přidá i řádek pipeline; volá se jen s --povolit-hosted")
    ap.add_argument("--max-dotazu", type=int, default=20,
                    help="tvrdý strop skutečných HTTP dotazů na hostované API za den a model (vč. opakování; výchozí 20)")
    ap.add_argument("--pary", default="", help="jen tyto páry/fotky (čárkami; id párů nebo názvy souborů kontrolní sady)")
    ap.add_argument("--max-paru", type=int, default=0,
                    help="nejvýš N párů, vybraných tak, aby pokryly rizikové formy (polévka, hromada, balené, kusy)")
    ap.add_argument("--limit", type=int, default=0, help="jen prvních N párů")
    ap.add_argument("--bez-cache", action="store_true", help="přepočítat všechny páry")
    ap.add_argument("--vystup", type=Path, default=KOREN / "runs", help="kam uložit report (výchozí runs/)")
    a = ap.parse_args(argv)

    slozka = a.data if a.data.is_absolute() else (Path.cwd() / a.data)
    if not slozka.is_dir():
        slozka = KOREN / a.data
    jen_po = slozka.is_dir() and bool(sorted((slozka / "data").glob("*.parquet")) or sorted(slozka.glob("*.parquet")))
    odhadci = list(dict.fromkeys(s.strip() for s in a.odhadce.split(",") if s.strip())) or (["vlm_po"] if jen_po else ["pipeline"])
    if jen_po:  # sada jen fotka po (Food Waste BB): párová pipeline nejde, jen odhadci „fotka po + gramy“
        nezname = [o for o in odhadci if o not in ODHADCI_PO]
        if nezname:
            print(f"CHYBA: sada jen fotka po nemá fotku před, odhadce {', '.join(nezname)} na ni nejde; k dispozici: "
                  f"{', '.join(ODHADCI_PO)}.")
            return 1
        if not _hosted_povolen(VLM_PO_URL, a.povolit_hosted):
            print(f"CHYBA: VLM_PO_URL={VLM_PO_URL} není lokální – fotky by odešly ven. Spusť jen sám, vědomě, s --povolit-hosted.")
            return 1
        if duvod := endpoint_po_dostupny():
            print(f"CHYBA: endpoint {VLM_PO_URL} / model {VLM_PO_MODEL} nedostupný ({duvod}).")
            return 1
        return main_jen_po(slozka, odhadci, None if a.bez_cache else a.vystup / "eval_fnusa_cache", a.vystup, a.limit,
                           a.povolit_hosted, [])
    if a.hosted_varianty:
        try:
            odhadci = list(dict.fromkeys(odhadci + registruj_hosted_varianty(
                [v.strip() for v in a.hosted_varianty.split(",") if v.strip()])))
        except ValueError as e:
            print(f"CHYBA: {e}")
            return 1
    nezname = [o for o in odhadci if o not in ODHADCI]
    if not odhadci or nezname:
        print(f"CHYBA: neznámý odhadce {', '.join(nezname) or '(prázdné)'}; k dispozici: {', '.join(ODHADCI)}.")
        return 1
    if any(o in POSILA_VEN for o in odhadci) and a.povolit_hosted and HOSTED_BACKEND is None:
        model = re.sub(r"[^A-Za-z0-9.-]+", "-", hosted_model())
        nainstaluj_pocitadlo(a.vystup / f"hosted_dotazy_{time.strftime('%Y%m%d')}_{model}.json", a.max_dotazu)

    if not slozka.is_dir():
        print(f"CHYBA: složka {a.data} neexistuje.")
        return 1
    hlaseni: list[str] = []
    if (slozka / "popisky.csv").exists() and not (slozka / "vahy.csv").exists():  # kontrolní sada (generované)
        if "food_r1" in odhadci and (duvod := food_r1_dostupny()):
            hlaseni.append(f"POZOR: food_r1 vynechán – endpoint FOOD_R1_URL neodpovídá ({duvod})")
            odhadci.remove("food_r1")
        if not odhadci:
            print(hlaseni[-1])
            return 1
        _otisk_kodu()
        return main_kontrola(slozka, odhadci, None if a.bez_cache else a.vystup / "eval_fnusa_cache", a.vystup, a.limit,
                             {o: info_treninku(o) for o in odhadci}, hlaseni, a.max_paru, a.povolit_hosted,
                             [x.strip() for x in a.pary.split(",") if x.strip()])
    data = nacti_vahy(slozka / "vahy.csv", hlaseni)
    if not data:
        for h in hlaseni:
            print(h)
        print(f"CHYBA: ve {slozka / 'vahy.csv'} nejsou žádné použitelné řádky – nejdřív nafotit, zvážit a zapsat "
              "(postup data/fnusa/POSTUP.md, kontrola: python -m training.check_sber).")
        return 1
    if "food_r1" in odhadci:
        duvod = food_r1_dostupny()
        if duvod:
            hlaseni.append(f"POZOR: food_r1 vynechán – endpoint FOOD_R1_URL neodpovídá ({duvod}); runbook docs/food-r1.md")
            print(hlaseni[-1])
            odhadci.remove("food_r1")
            if not odhadci:
                return 1
    synteticke = any(r.synteticke for rr in data.values() for r in rr)
    ids = sorted(data)[: a.limit or None]
    if a.pary:
        ids = [x.strip() for x in a.pary.split(",") if x.strip() in data]
    elif a.max_paru:
        kand = []
        for id_ in ids:
            rr = data[id_]
            try:
                comps = kontext_jidla(rr[0].datum, jidlo_na_stitku(rr), rr[0].dieta)
            except Exception:  # noqa: BLE001
                comps = []
            kand.append((id_, zdrojova_fotka(id_) or id_, rizikove_tagy(comps), sum(0.15 < r.zbylo < 0.85 for r in rr)))
        ids = vyber_paru(kand, a.max_paru)
        print(f"Vybrané páry (--max-paru {a.max_paru}): {', '.join(ids)}", flush=True)
    if not plan_hosted(odhadci, len(ids), a.povolit_hosted):
        return 1
    cache = None if a.bez_cache else a.vystup / "eval_fnusa_cache"
    _otisk_kodu()
    print(f"{slozka}: {len(ids)} párů" + (" (SYNTETIKA)" if synteticke else "") + f", odhadci {', '.join(odhadci)}", flush=True)
    trenink = {o: info_treninku(o) for o in odhadci}
    for o in odhadci:
        print(f"  {o}: {popis_treninku(trenink[o])}", flush=True)
    vysledky: dict[str, list[VysledekParu]] = {o: [] for o in odhadci}
    t0 = time.perf_counter()
    for k, id_ in enumerate(ids, 1):
        for o in odhadci:
            v = vyhodnot_par(slozka, id_, data[id_], o, cache, hlaseni)
            vysledky[o].append(v)
            stav = f"CHYBA {v.chyba}" if v.chyba else f"{v.sekundy:.1f} s" + (" (cache)" if v.z_cache else "")
            print(f"  [{k}/{len(ids)}] {o} {id_}: {stav}", flush=True)
    text, pol, korekce = report(slozka, vysledky, hlaseni, synteticke, a.aplikuj_korekci, trenink)
    text += f"\nCelkem {time.perf_counter() - t0:.0f} s, kód app/vision {_otisk_kodu()}.\n"

    a.vystup.mkdir(parents=True, exist_ok=True)
    zn = time.strftime("%Y%m%d_%H%M%S") + ("_syntetika" if synteticke else "")
    (a.vystup / f"eval_fnusa_{zn}.md").write_text(text, encoding="utf-8")
    radky = []
    for o in odhadci:
        if pol[o]:
            kor, _ = korekce_loo(pol[o])
            radky += [{"odhadce": o, **asdict(p), "zbylo_korekce_loo": k} for p, k in zip(pol[o], kor)]
    if radky:
        with (a.vystup / f"eval_fnusa_{zn}.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(radky[0]))
            w.writeheader()
            w.writerows(radky)
    kj = {o: {k.forma: {"metoda": k.zvoleno, "n": k.n, "loo_mae_bez": k.mae_bez, "loo_mae": k.mae, "uzly": k.uzly}
              for k in ks if k.zvoleno != "zadna"} for o, ks in korekce.items()}
    if any(kj.values()):
        (a.vystup / f"korekce_fnusa_{zn}.json").write_text(json.dumps(
            {"aplikovano": a.aplikuj_korekci, "odhadci": kj}, ensure_ascii=False, indent=1), encoding="utf-8")
    print()
    print(text)
    print(f"Report: {a.vystup / f'eval_fnusa_{zn}.md'}")
    return 0 if any(not v.chyba for vs in vysledky.values() for v in vs) else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
