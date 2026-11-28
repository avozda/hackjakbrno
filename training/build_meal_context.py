"""Kitchen data -> one machine-readable table of meal components (app/vision/kontext_jidel.csv).

    .venv/Scripts/python.exe -m training.build_meal_context

One row per (datum, jidlo, dieta, receptura) for the whole menu week and diets 3/4/9, with the
columns of `app.vision.menu.MealComponent` (status/odhad.md, ROZHRANÍ) plus provenance:

- kj, bilkoviny_g, sacharidy_g, tuky_g: `_vysledek` columns of nutricni-hodnoty-receptury-doplnene.csv
  (the corrected layer). These are what intake is computed from; grams never change them.
- podil_kj: the component's share of the energy on its tray (`podnos`). Diet 9 trays carry two menu
  meals (Sn + Př, Ve + V2), so `podnos` groups them; for every other tray podnos == jidlo.
- gramy_norma / gramy_zdroj / poznamka: expected portion weight and where it comes from, first hit wins:
    1. weight in the recipe name ("máslo (10 g) 2 ks", "chléb 0,12", "šunka 0,05 kg")      -> nazev
    2. whole-recipe weight the kitchen added in nutricni-hodnoty-doplneni.csv (příloha)      -> doplneni
    3. gramaz-pokrmu.csv by dish type (NORM_RULES)                                          -> norma
    4. portion pack in the ingredient name ("rohlík 43g", "flora 20 g") x count              -> suroviny
    5. sum of ingredients: kJ (or protein for raw meat) / reference density x cooking yield -> suroviny
    6. typical piece weight (TYPICAL)                                                       -> odhad
  Range rules for gramaz-pokrmu.csv values (written into `poznamka` of every row that uses them):
    "85-95g" -> midpoint; "200g/250g", "120g/60g" -> first value (standard portion, the second is
    the alternative portion); "50/80g" next to "hov/vepř+kuř" -> by meat (beef/pork 50, chicken 80);
    "80,120,160g" -> middle value (small/standard/large).
- gramy_min / gramy_max: chosen weight ± UNCERTAINTY by source (name/pack 5 %, kitchen-stated 15 %,
  norm 20 %, meat + sauce norm 30 %, ingredients 30 %, typical 40 %), widened to the ingredient sum
  where the two disagree. Not calibrated against weighed portions.
- nadoba: bowl / cup / small bowl / plate / portion pack / loose on the tray (rules in container()).
- gramy_suroviny: step 5 for every recipe as a cross-check; rows where it disagrees with the chosen
  weight by more than x1.6 are flagged in `poznamka` (sauce/soup water is not an ingredient, so
  suroviny underestimate liquid dishes).
- foto: what fotky-parovani.csv saw on the 14 photos for this row (ano / jine: <popis>).

Re-runnable, deterministic, no network.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from app.vision.menu import describe

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "hack-jak-brno-kolik-toho-pacient-snedl"
OUT = REPO / "app" / "vision" / "kontext_jidel.csv"  # shipped with the package, see app.vision.menu

DIETS = ("3", "4", "9")
# Diet 9 trays carry two menu meals (CTI-ME.txt); the label names the first one.
TRAY_OF_MEAL = {"Př": "Sn", "V2": "Ve"}

COLUMNS = [
    "datum", "den", "jidlo", "podnos", "dieta", "receptura", "kategorie", "forma",
    "gramy_norma", "gramy_min", "gramy_max", "gramy_zdroj", "gramy_suroviny", "nadoba", "kj", "bilkoviny_g", "sacharidy_g", "tuky_g",
    "podil_kj", "prompt", "foto", "poznamka",
]


def plain(recipe: str) -> str:
    return recipe.lower().lstrip("* ").strip()


# ---------------------------------------------------------------- kategorie + forma (first match)
# kategorie: polevka|maso|priloha|zelenina|smisene|pecivo|balene|napoj, plus ovoce (fresh fruit,
# compote) and omacka (sauce served apart), which the interface list did not cover.
# forma: tekute (fill level) | hromada (heap on a plate) | kusy (countable pieces/slices)
#        | celek (one whole item) | balene (portion pack)
CATEGORY_RULES: list[tuple[str, str, str]] = [
    (r"polévk|vývar", "polevka", "tekute"),
    (r"mléko|mleko|čaj|káv|kakao|nápoj|džus", "napoj", "tekute"),
    (r"kompot", "ovoce", "tekute"),
    (r"rizot|nákyp|žemlovk|špecle s |těstovinový salát", "smisene", "hromada"),
    (r"palačink", "smisene", "kusy"),
    (r"jablk|hrušk|banán|mandarink|pomeranč|kiwi", "ovoce", "celek"),
    (r"pomazánka", "smisene", "hromada"),
    (r"frikas|guláš|perkelt|ragú|svíčkov|na kmíně|játra|haše", "maso", "hromada"),
    (r"omáčk", "omacka", "hromada"),
    (r"salát|kapust|špenát", "zelenina", "hromada"),
    (r"kaše|rýž|těstovin|špecle|kus-kus|kuskus|nudle", "priloha", "hromada"),
    (r"brambor|knedlík", "priloha", "kusy"),
    (r"řízek|plátek|filé|pečen|kuř|krůt|vepř|hověz|žebír|steak|sekan|karban", "maso", "kusy"),
    (r"zelenin", "zelenina", "hromada"),
    (r"máslo|flora|džem|med\b|med 1|jogurt|tvaroh|sýr|lučina|žervé|šunk|salám", "balene", "balene"),
    (r"chléb|chleb|toust|rohlík|rohlik|konti|banketk|dalamán|kaiserk|loupáč|vánočk|suk|housk", "pecivo", "celek"),
]


def category(recipe: str) -> tuple[str, str]:
    name = plain(recipe)
    for pattern, kat, forma in CATEGORY_RULES:
        if re.search(pattern, name):
            if kat == "pecivo" and (piece_count(name) > 1 or re.search(r"chléb|chleb|toust", name)):
                forma = "kusy"  # slices of bread or several rolls
            if kat == "balene" and re.search(r"\bkg\b|0,05 kg|sýr eidam|salám|šunka vakuovan", name):
                forma = "kusy"  # sliced deli/cheese, not a sealed single-serving portion pack
            return kat, forma
    return "smisene", "hromada"


def piece_count(name: str) -> int:
    m = re.search(r"(\d+)\s*ks\b", name)
    return int(m.group(1)) if m else 1


# ---------------------------------------------------------------- gramaz-pokrmu.csv
def parse_norm(text: str, meat: str | None = None) -> tuple[float, str]:
    """Grams from a gramaz-pokrmu value + the rule used ('200g/250g' -> 200, ...)."""
    t = text.replace("ml", "g").replace(" ", "")
    if "," in t:  # 80,120,160g: small / standard / large
        vals = [float(v) for v in re.findall(r"\d+", t)]
        return vals[len(vals) // 2], f"výčet {text} → prostřední hodnota"
    if "-" in t:
        a, b = (float(v) for v in re.findall(r"\d+", t)[:2])
        return (a + b) / 2, f"rozsah {text} → střed"
    if "/" in t:
        a, b = (float(v) for v in re.findall(r"\d+", t)[:2])
        if meat is not None:
            return (b if meat == "kuř" else a), f"{text} hov/vepř/kuř → podle masa ({meat})"
        return a, f"{text} → první hodnota (základní porce)"
    return float(re.findall(r"\d+(?:\.\d+)?", t)[0]), ""


# (regex on recipe name, gramaz-pokrmu `pokrm`, note). First match wins.
NORM_RULES: list[tuple[str, str, str]] = [
    (r"polévk", "Polévky", "ml ≈ g"),
    (r"pomazánka", "Pomazánky", ""),
    (r"těstovinový salát|špecle s ", "Míchané těstoviny", ""),
    (r"kompot|salát", "kompoty/saláty cca", ""),
    (r"frikas|guláš|perkelt|ragú", "Guláše", "maso v omáčce jako guláš"),
    (r"haše", "Haše", ""),
    (r"nákyp|žemlovk", "Nákypy", ""),
    (r"kaše", "bramborová kaše", ""),
    (r"brambor", "brambory", ""),
    (r"rýž", "rýže", ""),
    (r"těstovin|špecle", "těstoviny", ""),
    (r"knedlík houskov", "houskový knedlík", ""),
    (r"omáčk", "Omáčky", ""),
    (r"kapust|špenát|zelenina", "Dušená zelenina", ""),
    (r"kuře pečen|pečené kuře", "Pečené kuře", ""),
    (r"filé", "Filé pečené", ""),
    (r"karban|karben", "Karbenátky", ""),
    (r"sekan", "Sekaná", ""),
    (r"uzen", "Maso - uzené", ""),
    (r"játra|kuř", "Tepelně upravené - kuřecí", "jen maso"),
    (r"krůt", "Tepelně upravené - krůtí", "jen maso"),
    (r"vepř|žebír|kotlet", "Tepelně upravené - vepřové", "jen maso"),
    (r"hověz|svíčkov", "Tepelně upravené - hovězí", "jen maso"),
    (r"chléb|chleb|toust", "chléb - porce", "d.9 100/50g nepoužito: chléb diety 9 má stejnou energii jako dieta 3"),
]
PIECE_NORMS: list[tuple[str, str]] = [(r"rohlík|rohlik", "rohlík"), (r"banketk", "grahamová banketka")]

# ---------------------------------------------------------------- ingredient densities
# (regex on surovina, kJ/100 g, protein g/100 g, cooked/raw yield, basis). Reference values of the
# usual Czech composition tables, rounded; basis "p" (protein) for raw meat/fish/egg, where the
# hospital system's kJ vary with the assumed fat. Yield: meat 0.7-0.85 (roasting/stewing loss),
# dry rice 2.5, dry pasta/lentils 2.3 (water absorbed), everything else 1.0. Bones: 0 g served.
DENSITY: list[tuple[str, float, float, float, str]] = [
    (r"kosti", 1, 0, 0.0, "kj"),
    (r"vepřov|hovězí", 600, 20, 0.7, "p"),
    (r"krůtí prsa|kuřecí prsa", 450, 23, 0.75, "p"),
    (r"kuřecí stehen", 600, 18, 0.75, "p"),
    (r"kuřecí játra", 550, 17, 0.8, "p"),
    (r"filé", 330, 16, 0.85, "p"),
    (r"tuňák", 800, 25, 1.0, "p"),
    (r"vejce", 600, 12.5, 1.0, "p"),
    (r"slanina", 1300, 15, 0.8, "kj"),
    (r"^šunka|minišunka", 450, 18, 1.0, "kj"),
    (r"salám", 900, 15, 1.0, "kj"),
    (r"pomazánkové máslo", 1100, 3, 1.0, "kj"),
    (r"pomazánkový krém", 900, 6, 1.0, "kj"),
    (r"máslo", 3050, 0.6, 1.0, "kj"),
    (r"flora", 1480, 0, 1.0, "kj"),
    (r"rama", 2600, 0, 1.0, "kj"),
    (r"mléko", 200, 3.3, 1.0, "kj"),
    (r"jogurt ovocný (?!dia)", 420, 3.5, 1.0, "kj"),
    (r"jogurt", 300, 4, 1.0, "kj"),
    (r"tvaroháček", 700, 7, 1.0, "kj"),
    (r"tvaroh", 600, 14, 1.0, "kj"),
    (r"smetana zakysaná", 600, 3, 1.0, "kj"),
    (r"smetana", 560, 3, 1.0, "kj"),
    (r"hermelín", 1300, 20, 1.0, "kj"),
    (r"sýr tavený|trojúhelníček", 1000, 12, 1.0, "kj"),
    (r"lučina", 1150, 7, 1.0, "kj"),
    (r"žervé", 1000, 8, 1.0, "kj"),
    (r"sýr", 1100, 28, 1.0, "kj"),
    (r"brambory", 330, 2, 1.0, "kj"),
    (r"rýže", 1480, 7, 2.5, "kj"),
    (r"čočka", 1400, 24, 2.3, "kj"),
    (r"pohanka", 1450, 13, 2.5, "kj"),
    (r"krupice", 1400, 11, 1.0, "kj"),
    (r"těstovina špecle", 606, 6.3, 1.0, "kj"),  # doplnění: 120 g hotové = 727,2 kJ
    (r"těstovin", 1500, 12, 2.3, "kj"),
    (r"palačinky", 900, 6, 1.0, "kj"),
    (r"knedlík", 950, 7, 1.0, "kj"),
    (r"mouka|strouhanka", 1450, 10, 1.0, "kj"),
    (r"cukr", 1700, 0, 1.0, "kj"),
    (r"sladidlo", 1000, 0, 1.0, "kj"),
    (r"olej", 3700, 0, 1.0, "kj"),
    (r"džem dia", 700, 0.3, 1.0, "kj"),
    (r"džem", 1000, 0.3, 1.0, "kj"),
    (r"med\b", 1350, 0.3, 1.0, "kj"),
    (r"kečup", 450, 1.5, 1.0, "kj"),
    (r"protlak", 350, 4, 1.0, "kj"),
    (r"ocet", 80, 0, 1.0, "kj"),
    (r"víno", 300, 0, 1.0, "kj"),
    (r"kopr|pažitka", 200, 3, 1.0, "kj"),
    (r"hrášek", 320, 5, 1.0, "kj"),
    (r"kukuřice", 380, 3, 1.0, "kj"),
    (r"směs s kukuřicí", 300, 3, 1.0, "kj"),
    (r"zeleninová směs", 150, 1.5, 1.0, "kj"),
    (r"zelí bílé", 200, 1, 1.0, "kj"),
    (r"zelí čínské", 60, 1.2, 1.0, "kj"),
    (r"okurky sterilované", 150, 0.5, 1.0, "kj"),
    (r"okurky", 55, 0.6, 1.0, "kj"),
    (r"paprika", 120, 1, 1.0, "kj"),
    (r"rajčata krájena", 90, 1, 1.0, "kj"),
    (r"rajčata", 80, 0.9, 1.0, "kj"),
    (r"celer", 100, 1.5, 1.0, "kj"),
    (r"cibule", 160, 1.2, 1.0, "kj"),
    (r"cuketa", 70, 1.2, 1.0, "kj"),
    (r"mrkev", 150, 0.9, 1.0, "kj"),
    (r"kapusta", 140, 3, 1.0, "kj"),
    (r"květák", 100, 2, 1.0, "kj"),
    (r"brokolice", 130, 3, 1.0, "kj"),
    (r"fazolové lusky", 130, 2, 1.0, "kj"),
    (r"žampiony", 100, 3, 1.0, "kj"),
    (r"banán", 400, 1.1, 1.0, "kj"),
    (r"hrušk", 230, 0.4, 1.0, "kj"),
    (r"jablk", 220, 0.3, 1.0, "kj"),
    (r"mandarink", 190, 0.8, 1.0, "kj"),
    (r"kompot švestky", 200, 0.5, 1.0, "kj"),
    (r"kompot", 300, 0.5, 1.0, "kj"),
    (r"loupáček|vánočka", 1500, 8, 1.0, "kj"),
    (r"suk", 1200, 9, 1.0, "kj"),
    (r"dalamánek", 1050, 9, 1.0, "kj"),
    (r"banketka", 1000, 10, 1.0, "kj"),
    (r"chléb toust|rohlík|konti|kaiserka", 1150, 9, 1.0, "kj"),
    (r"chléb", 1000, 7, 1.0, "kj"),
]

# Typical served weight when nothing else is known (last resort, gramy_zdroj = odhad).
TYPICAL: list[tuple[str, float]] = [
    (r"mléko|mleko", 250), (r"jogurt", 150), (r"med\b|džem", 20), (r"jablk|hrušk", 150),
    (r"banán", 120), (r"mandarink", 80), (r"trojúhelník", 17),
]
MIN_PLAUSIBLE_G = 10  # below this the kitchen kJ are suspect (sýr trojúhelník 1ks = 56 kJ)

PACK_MAX_G = 160  # "rohlík 43g" is a portion pack, "chléb slunečnicový 450g" a whole loaf


def density(surovina: str) -> tuple[float, float, float, str] | None:
    s = surovina.lower()
    for pattern, kj, p, y, basis in DENSITY:
        if re.search(pattern, s):
            return kj, p, y, basis
    return None


def pack_grams(surovina: str) -> float | None:
    m = re.search(r"(\d+(?:[,.]\d+)?)\s*g\b", surovina.lower())
    if not m:
        return None
    g = float(m.group(1).replace(",", "."))
    return g if g <= PACK_MAX_G else None


def name_grams(name: str) -> float | None:
    """Weight written in the recipe name, times the piece count ('máslo (10 g) 2 ks' -> 20)."""
    m = re.search(r"\b0[,.](\d{2,3})\b", name)  # 'chléb 0,12', 'šunka 0,05 kg', 'šunka vakuovaná 0,10'
    if m:
        return float("0." + m.group(1)) * 1000
    m = re.search(r"(\d+(?:[,.]\d+)?)\s*g\b", name)
    if m:
        return float(m.group(1).replace(",", ".")) * piece_count(name)
    return None


@dataclass(frozen=True)
class Ingredient:
    surovina: str
    kj: float
    protein: float
    grams: float | None = None  # known weight (doplnění)


def ingredient_grams(ing: Ingredient) -> float | None:
    """Served (cooked) grams of one ingredient, or None if its density is unknown."""
    if ing.grams is not None:
        return ing.grams
    d = density(ing.surovina)
    if d is None:
        return None
    kj100, p100, yld, basis = d
    raw = 100 * ing.protein / p100 if basis == "p" and p100 and ing.protein > 0 else 100 * ing.kj / kj100
    return raw * yld


def grams_from_ingredients(ings: list[Ingredient]) -> tuple[float | None, str]:
    total_kj = sum(i.kj for i in ings) or 1.0
    grams, unknown = 0.0, []
    for i in ings:
        g = ingredient_grams(i)
        if g is None:
            unknown.append(i)
        else:
            grams += g
    if sum(i.kj for i in unknown) / total_kj > 0.1:
        return None, "neznámá hustota: " + ", ".join(i.surovina for i in unknown)
    note = "suroviny ÷ hustota × výtěžnost (maso 0,7–0,85, rýže 2,5, těstoviny 2,3), bez vody v omáčce"
    if unknown:
        note += "; bez " + ", ".join(i.surovina for i in unknown)
    return grams, note


# Relative uncertainty of the chosen weight by how it was obtained (half-width of gramy_min..max).
# A declared pack is tight; a kitchen norm is what a ladle aims at, not what lands on the plate;
# ingredient sums carry the density and yield assumptions. Not calibrated: no weighed FNUSA pairs yet.
UNCERTAINTY: list[tuple[str, float]] = [
    ("gramáž z názvu", 0.05), ("balení", 0.05), ("doplnění", 0.15), ("maso +", 0.30),
    (" ks", 0.10), ("gramaz:", 0.20), ("suroviny ÷", 0.30), ("typická", 0.40),
]


def uncertainty(note: str) -> float:
    return next((u for key, u in UNCERTAINTY if key in note), 0.40)


def container(kat: str, forma: str) -> str:
    """Where the component sits on the tray (for the estimator's prompt)."""
    if kat == "polevka":
        return "bowl"
    if kat == "napoj":
        return "cup"
    if forma == "tekute":
        return "small bowl"
    if forma == "balene":
        return "portion pack"
    if kat == "pecivo":
        return "on the tray or a small plate"
    if forma == "celek":
        return "loose on the tray"
    if kat == "zelenina" and re.search(r"hromada", forma):
        return "plate or small bowl"
    return "plate"


def portion(recipe: str, ings: list[Ingredient], norms: dict[str, str],
            declared: dict[str, tuple[float, str]]) -> tuple[float | None, str, str]:
    """(grams, zdroj, note) for one recipe: name > declared > norm > pack > ingredients > typical."""
    name = plain(recipe)
    kat, _ = category(recipe)
    g = name_grams(name)
    if g is not None:
        return g, "nazev", "gramáž z názvu receptury"
    if recipe in declared:
        return declared[recipe][0], "doplneni", declared[recipe][1]
    single_pack = pack_grams(ings[0].surovina) if len(ings) == 1 else None
    if kat == "pecivo" and single_pack:  # the roll's own pack beats the generic 'rohlík 40g'
        return pack_portion(ings[0], single_pack, name)
    for pattern, pokrm, note in NORM_RULES:
        if re.search(pattern, name):
            meat = "kuř" if re.search(r"kuř", name) else ("vepř" if re.search(r"vepř|hověz", name) else None)
            g, rule = parse_norm(norms[pokrm], meat if "/" in norms[pokrm] and "hov" in pokrm else None)
            sauce = gravy(name, pokrm, ings)
            if sauce:
                g += parse_norm(norms[sauce])[0]
                note = f"maso + {sauce} {norms[sauce]} (receptura zahuštěná moukou)"
            return g, "norma", "; ".join(x for x in (f"gramaz: {pokrm} {norms[pokrm]}", rule, note) if x)
    for pattern, pokrm in PIECE_NORMS:
        if re.search(pattern, name) and ings:
            unit, _ = parse_norm(norms[pokrm])
            n = piece_count(name) if re.search(r"\d+\s*ks", name) else snap(ings[0], unit)
            return unit * n, "norma", f"gramaz: {pokrm} {norms[pokrm]} × {n} ks"
    if single_pack:
        return pack_portion(ings[0], single_pack, name)
    g, note = grams_from_ingredients(ings) if ings else (None, "")
    if g is not None and g >= MIN_PLAUSIBLE_G:
        return g, "suroviny", note
    for pattern, typical in TYPICAL:
        if re.search(pattern, name):
            why = f"suroviny dávají {g:.1f} g (nevěrohodné, kJ v datech?)" if g is not None else "suroviny nic"
            return typical, "odhad", f"typická hmotnost kusu/porce; {why}"
    if g is not None:
        return g, "suroviny", note
    return None, "odhad", "hmotnost neznámá"


def gravy(name: str, pokrm: str, ings: list[Ingredient]) -> str | None:
    """Meat norms weigh the meat only. A recipe thickened with flour (not a schnitzel's dredging)
    is served with its sauce: + 'Omáčky' when it has milk/cream, else + 'Šťávy'."""
    if not pokrm.startswith("Tepelně upravené") or "řízek" in name:
        return None
    sur = " ".join(i.surovina.lower() for i in ings)
    if "mouka" not in sur:
        return None
    return "Omáčky" if re.search(r"mléko|smetana", sur) else "Šťávy"


def snap(ing: Ingredient, unit: float) -> int:
    g = ingredient_grams(ing)
    return max(1, round(g / unit)) if g else 1


def pack_portion(ing: Ingredient, unit: float, name: str) -> tuple[float, str, str]:
    if re.search(r"\d+\s*ks", name):
        n, how = piece_count(name), "počet z názvu"
    else:
        n, how = snap(ing, unit), "počet z energie"
    return unit * n, "suroviny", f"balení „{ing.surovina}“ {unit:g} g × {n} ({how})"


# ---------------------------------------------------------------- build
def _read(name: str) -> pl.DataFrame:
    return pl.read_csv(SRC / name, encoding="utf8", infer_schema_length=0)  # all str, cast below


def build() -> pl.DataFrame:
    rec = _read("nutricni-hodnoty-receptury-doplnene.csv").filter(pl.col("dieta").is_in(DIETS))
    sur = _read("nutricni-hodnoty-suroviny.csv")
    dop = _read("nutricni-hodnoty-doplneni.csv")
    norms = dict(_read("gramaz-pokrmu.csv").select("pokrm", "gramaz").iter_rows())
    foto = _read("fotky-parovani.csv").filter(pl.col("receptura").is_not_null())

    key = ("datum", "dieta", "jidlo", "receptura")
    ings: dict[tuple[str, ...], list[Ingredient]] = defaultdict(list)
    for r in sur.iter_rows(named=True):
        ings[tuple(r[k] for k in key)].append(
            Ingredient(r["surovina"], float(r["energie_kj"]), float(r["bilkoviny_g"])))
    declared: dict[str, tuple[float, str]] = {}
    for r in dop.iter_rows(named=True):
        k = tuple(r[c] for c in key)
        g = float(r["hmotnost_cista_g"])
        if r["doplnena_slozka"].startswith("příloha"):  # the whole recipe, weight stated by the kitchen
            declared[r["receptura"]] = (g, f"doplnění: {r['predpoklad']}")
        ings[k].append(Ingredient(r["doplnena_slozka"], float(r["energie_kj"]), float(r["bilkoviny_g"]), g))
    photo = {
        (r["datum"], r["jidelnicek_dieta"], r["jidlo"], r["receptura"]):
            r["na_fotce"] + (f": {r['na_fotce_popis']}" if r["na_fotce_popis"] else "")
        for r in foto.iter_rows(named=True)
    }

    rows = []
    for r in rec.iter_rows(named=True):
        k = tuple(r[c] for c in key)
        recipe = r["receptura"]
        kat, forma = category(recipe)
        g, zdroj, note = portion(recipe, ings.get(k, []), norms, declared)
        g_sur, _ = grams_from_ingredients(ings[k]) if ings.get(k) else (None, "")
        if kat == "pecivo" and re.search(r"× [2-9]", note):
            forma = "kusy"  # several rolls (count known from the energy, not the name)
        rel = uncertainty(note)
        g_min, g_max = (g * (1 - rel), g * (1 + rel)) if g else (None, None)
        if g and g_sur and kat != "polevka" and not 1 / 1.6 <= g_sur / g <= 1.6:  # soup water isn't an ingredient
            note += f"; POZOR suroviny dávají {g_sur:.0f} g (interval rozšířen)"
            g_min, g_max = min(g_min, g_sur), max(g_max, g_sur)
        note += f"; nejistota ±{rel:.0%}"
        rows.append({
            "datum": r["datum"], "den": r["den"], "jidlo": r["jidlo"],
            "podnos": TRAY_OF_MEAL.get(r["jidlo"], r["jidlo"]), "dieta": r["dieta"], "receptura": recipe,
            "kategorie": kat, "forma": forma,
            "gramy_norma": round(g, 1) if g else None,
            "gramy_min": round(g_min, 1) if g_min else None, "gramy_max": round(g_max, 1) if g_max else None,
            "gramy_zdroj": zdroj, "gramy_suroviny": round(g_sur, 1) if g_sur else None,
            "nadoba": container(kat, forma),
            "kj": float(r["energie_kj_vysledek"]), "bilkoviny_g": float(r["bilkoviny_g_vysledek"]),
            "sacharidy_g": float(r["sacharidy_g_vysledek"]), "tuky_g": float(r["tuky_g_vysledek"]),
            "prompt": describe(recipe), "foto": photo.get(k, ""), "poznamka": note,
        })
    df = pl.DataFrame(rows)
    tray = ["datum", "dieta", "podnos"]
    df = df.with_columns((pl.col("kj") / pl.col("kj").sum().over(tray)).round(4).alias("podil_kj"))
    return df.select(COLUMNS).sort("datum", "dieta", "podnos", "jidlo", pl.col("kj"), descending=[False] * 4 + [True])


def main() -> None:
    df = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.write_csv(OUT)
    n_rec = df.select("receptura").n_unique()
    print(f"{OUT.relative_to(REPO)}: {df.height} řádků, {n_rec} receptur, "
          f"{df.select('datum', 'dieta', 'podnos').n_unique()} podnosů")
    print(df.group_by("gramy_zdroj").agg(pl.col("receptura").n_unique().alias("receptur")).sort("gramy_zdroj"))
    flagged = df.filter(pl.col("poznamka").str.contains("POZOR")).select("receptura", "gramy_norma", "poznamka").unique()
    if flagged.height:
        print(f"norma vs suroviny nesedí ({flagged.height}):")
        for rec_, g, note in flagged.iter_rows():
            print(f"  {rec_}: {g} g; {note.split('; POZOR ')[-1]}")


if __name__ == "__main__":
    main()
