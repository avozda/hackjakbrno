"""Hospital menu: (date, meal, diet) -> components on the tray with nutrients per portion.

The closed set of recipes is what makes the vision task tractable: the model only has to tell
2-5 known components apart. Food form and expected container are derived from the recipe
name with keyword rules (Czech kitchen vocabulary); unknown names fall back to "plate/kase".
"""

from __future__ import annotations

import csv
import time
import re
from dataclasses import dataclass
from typing import Any
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "hack-jak-brno-kolik-toho-pacient-snedl"
RECIPES_CSV = DATA_DIR / "nutricni-hodnoty-receptury-doplnene.csv"

# label diet -> menu diet column (CTI-ME.txt: label "dieta 2" matches menu diet 4)
LABEL_TO_MENU_DIET = {"2": "4"}

# Trays that carry two meals at once (CTI-ME.txt): diet 9 gets the morning snack with breakfast
# and the second dinner with dinner. The label names only the first meal.
MEALS_ON_TRAY = {("9", "Sn"): ("Sn", "Př"), ("9", "Ve"): ("Ve", "V2")}

# (regex on recipe name, form, container, english prompt for SigLIP)
# form: kusy = separate pieces, platek = slice/fillet, kase = mash/sauce/veg, sypke = rice/pasta,
#       tekute = soup/drink, celek = whole item (fruit, packaged)
RULES: list[tuple[str, str, str, str]] = [
    (r"polévk|vývar", "tekute", "bowl", "soup"),
    (r"čaj|káv|mléko|kakao|džus|nápoj", "tekute", "cup", "drink"),
    (r"rizot", "sypke", "plate", "risotto rice"),
    (r"palačink|žemlovk|nákyp", "kase", "plate", "baked dish or pancakes"),
    (r"jogurt|tvaroh|puding|kompot|ovocná dřeň|přesnídáv", "kase", "box", "yogurt or compote in a cup"),
    (r"hrušk|jablk|banán|pomeranč|mandarink|kiwi|ovoce", "celek", "box", "fresh fruit"),
    (r"máslo|džem|med\b|sýr|lučina|pomazánk|paštik|šunk|salám", "kase", "box", "spread or cheese portion"),
    (r"chléb|chleb|rohlík|rohlik|housk|veka|pečivo|banketk|knedlík|dalamán|kaiserk|loupáč|vánočk|suk_|toust", "kusy", "plate", "bread or dumplings"),
    (r"brambor(?!.*kaš)|hranolk|krokety|americké", "kusy", "plate", "boiled potatoes"),
    (r"kaše", "kase", "plate", "mashed potatoes"),
    (r"rýž|těstovin|špecle|kus-kus|kuskus|nudle|bulgur", "sypke", "plate", "rice or pasta"),
    (r"pečen|plátek|řízek|filé|ryb|kuř|krůt|vepř|hověz|steak|sekan|karbanát|maso|žebír|játra", "platek", "plate", "cooked meat"),
    (r"omáčk|šťáv|guláš|perkelt|ragú|haše", "kase", "plate", "meat sauce stew"),
    (r"kapust|špenát|zelí|mrkev|zelenin|fazol|čočk|hrách|salát|rajč|okurk|brokolic|květák", "kase", "plate", "cooked vegetables"),
]


# A rule above groups items that look different (butter and ham, a slice of bread and a roll).
# Two items of one tray that share a prompt are a coin toss for SigLIP: on the FNUSA photos they
# were swapped (IoU 0 for both). The prompt is refined per item; form and container stay the rule's.
SPECIFIC_PROMPTS: list[tuple[str, str]] = [
    (r"máslo|flora", "butter portion"),
    (r"džem|med\b", "jam portion"),
    (r"šunk|salám", "sliced ham"),
    (r"pomazánk|lučina|žervé|paštik", "cheese spread"),
    (r"sýr", "sliced cheese"),
    (r"banketk|rohlík|rohlik|housk|kaiserk|dalamán", "bread roll"),
    (r"loupáč|vánočk", "sweet pastry"),
    (r"chléb|chleb|toust", "slice of bread"),
    (r"knedlík", "dumplings"),
    (r"jablk", "apple"),
    (r"hrušk", "pear"),
    (r"banán", "banana"),
    (r"pomeranč|mandarink", "orange"),
]


# Detailed prompts for the meal context (app/vision/kontext_jidel.csv). They extend `classify()`:
# a recipe matched here gets a description that tells it apart from every other component of its
# tray (soup vs stew, butter vs ham, rye slice vs roll); anything else falls back to classify().
# Kept apart from SPECIFIC_PROMPTS on purpose: those feed the live pipeline whose FNUSA component
# IoU was measured with them; switching the pipeline to these is the pipeline owner's call.
DETAIL_PROMPTS: list[tuple[str, str]] = [
    # soups
    (r"polévka celerov", "creamy celery soup"),
    (r"polévka cuketov", "creamy zucchini soup"),
    (r"polévka květákov", "smooth cauliflower soup"),
    (r"polévka rajsk", "tomato soup with rice"),
    (r"polévka drůbeží s drobením", "chicken broth with egg barley"),
    (r"polévka drůbeží s nudlemi", "chicken noodle soup"),
    (r"polévka hovězí s masovou", "beef broth with meat dumplings"),
    (r"polévka hovězí s mušličk", "beef broth with pasta shells"),
    (r"polévka krupicov", "semolina soup"),
    (r"polévka cibulov", "onion soup"),
    (r"polévka charčo", "spicy beef and rice soup"),
    (r"polévka zeleninov", "vegetable soup with buckwheat"),
    # spreads (must come before "filé" so "pomazánka z rybího filé" is a spread, not a baked fillet)
    (r"pomazánka hermelín", "camembert cheese spread"),
    (r"pomazánka mrkv", "orange carrot spread"),
    (r"pomazánka tvarohová", "quark spread with red pepper"),
    (r"pomazánka z rybího", "fish spread"),
    (r"pomazánka zakarpat", "yellow cheese spread with paprika"),
    # mixed dishes and mains
    (r"rizot", "risotto with pork, vegetables and cheese"),
    (r"špecle s ", "spaetzle with peas, tomato sauce and tuna"),
    (r"těstovinový salát", "pasta salad with chicken and pesto"),
    (r"palačink", "pancakes with sweet quark filling"),
    (r"žemlovk", "bread pudding with apples and quark"),
    (r"cuketový nákyp", "zucchini and carrot bake with meat"),
    (r"frikas", "turkey fricassee in white sauce with vegetables"),
    (r"krůtí kostky", "turkey cubes in caraway gravy"),
    (r"guláš", "pork goulash"),
    (r"perkelt", "pork strips in paprika cream sauce"),
    (r"pečeně selsk", "sliced roast pork with gravy"),
    (r"vepřové maso - pečen", "roast pork slices"),
    (r"plátek na majoránce", "pork cutlet with marjoram gravy"),
    (r"žebírk", "pork chop in creamy mushroom sauce"),
    (r"svíčkov", "beef sirloin in cream vegetable sauce"),
    (r"hovězí maso vařen", "boiled beef slices"),
    (r"játra", "chicken livers with onion"),
    (r"kuře pečen", "roast chicken leg quarter"),
    (r"smažený kuřecí", "breaded fried chicken schnitzel"),
    (r"kuřecí řízek přírodní", "plain chicken breast steak"),
    (r"filé", "baked fish fillet with herbs"),
    # sides, sauces, vegetables
    (r"těstoviny špecle", "spaetzle pasta"),
    (r"farfalle", "bow-tie pasta"),
    (r"rýže .*čočk", "jasmine rice with black lentils"),
    (r"rýže", "jasmine rice"),
    (r"brambory s pažitk", "boiled potatoes with chives"),
    (r"brambory s petržel", "boiled potatoes with parsley"),
    (r"brambor", "boiled potatoes"),
    (r"knedlík", "sliced bread dumplings"),
    (r"omáčka koprov", "creamy dill sauce"),
    (r"kapust", "stewed savoy cabbage"),
    (r"špenát", "creamed spinach"),
    (r"salát okurkov", "cucumber salad"),
    (r"salát zelný", "white cabbage salad with dill"),
    (r"salát feferonkov", "pepper salad with peas and cheese"),
    (r"salát rajčatov", "tomato salad"),
    (r"salát z čínského", "chinese cabbage salad"),
    # packaged and cold items
    (r"máslo pomazánkové", "spreadable butter tub"),
    (r"máslo flora", "margarine portion cup"),
    (r"máslo", "butter portion in foil"),
    (r"džem", "jam portion pack"),
    (r"med\b|med 1", "honey portion pack"),
    (r"jogurt proteinov", "protein yogurt cup"),
    (r"jogurt ovocn", "fruit yogurt cup"),
    (r"jogurt", "plain white yogurt cup"),
    (r"tvarohá", "sweet quark dessert cup"),
    (r"tvaroh", "quark portion"),
    (r"lučina", "cream cheese tub"),
    (r"žervé šunkov", "ham cream cheese cup"),
    (r"žervé", "chive cream cheese cup"),
    (r"trojúhelník", "processed cheese triangle"),
    (r"sýr eidam", "sliced yellow cheese"),
    (r"salám", "sliced ham sausage"),
    (r"šunka mini", "mini ham pack"),
    (r"šunk", "sliced pink ham"),
    # bread
    (r"chléb slunečnic|chlebsl", "sunflower seed bread slices"),
    (r"chl[eé]b finsk", "dark rye bread slices"),
    (r"toust", "white toast bread slices"),
    (r"chléb|chleb", "slices of rye bread"),
    (r"konti", "soft white rolls"),
    (r"kaiserk", "kaiser rolls"),
    (r"dalamán", "dark bread roll"),
    (r"suk", "pumpkin seed bread roll"),
    (r"loupáč", "sweet crescent rolls"),
    (r"vánočk", "sweet braided bread"),
    (r"banketk", "small brown graham roll"),
    (r"rohlík|rohlik", "white bread roll"),
    # fruit, drinks
    (r"kompot brosk", "peach compote"),
    (r"kompot švestk", "plum compote"),
    (r"jablk", "apple"),
    (r"hrušk", "pear"),
    (r"banán", "banana"),
    (r"mandarink", "mandarin orange"),
    (r"mléko|mleko", "cup of milk"),
]


def describe(recipe: str) -> str:
    """English prompt that tells this recipe apart from the other components of its tray."""
    name = recipe.lower().lstrip("*")
    for pattern, prompt in DETAIL_PROMPTS:
        if re.search(pattern, name):
            return prompt
    return classify(recipe)[2]


@dataclass(frozen=True)
class Component:
    recipe: str
    form: str
    container: str
    prompt: str
    energy_kj: float
    protein_g: float
    carbs_g: float
    fat_g: float


def classify(recipe: str) -> tuple[str, str, str]:
    name = recipe.lower().lstrip("*")
    for pattern, form, container, prompt in RULES:
        if re.search(pattern, name):
            for spec, p in SPECIFIC_PROMPTS:
                if re.search(spec, name):
                    return form, container, p
            return form, container, prompt
    return "kase", "plate", "food"


def _f(x: str) -> float:
    return float(x.replace(",", ".")) if x else 0.0


@lru_cache(maxsize=1)
def _rows() -> list[dict[str, str]]:
    with RECIPES_CSV.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def meals_on_tray(meal: str, label_diet: str) -> tuple[str, ...]:
    """Menu meal codes served on the tray whose label says `meal`."""
    diet = LABEL_TO_MENU_DIET.get(label_diet, label_diet)
    return MEALS_ON_TRAY.get((diet, meal), (meal,))


def components(date: str, meal: str, label_diet: str) -> list[Component]:
    """Components for a tray label. date 'YYYY-MM-DD', meal 'Sn'|'Ob'|'Ve'|..., diet from the label."""
    diet = LABEL_TO_MENU_DIET.get(label_diet, label_diet)
    meals = meals_on_tray(meal, label_diet)
    out: list[Component] = []
    for r in _rows():
        if r["datum"] == date and r["jidlo"] in meals and r["dieta"] == diet:
            form, container, prompt = classify(r["receptura"])
            out.append(
                Component(
                    recipe=r["receptura"],
                    form=form,
                    container=container,
                    prompt=prompt,
                    energy_kj=_f(r["energie_kj_vysledek"]),
                    protein_g=_f(r["bilkoviny_g_vysledek"]),
                    carbs_g=_f(r["sacharidy_g_vysledek"]),
                    fat_g=_f(r["tuky_g_vysledek"]),
                )
            )
    return out


# ---------------------------------------------------------------- meal context (status/odhad.md)
# Next to this module, not under data/: the api image and `railway up` take app/ but skip data/fnusa/.
CONTEXT_CSV = Path(__file__).resolve().with_name("kontext_jidel.csv")
MENU_DIETS = ("3", "4", "9")
# Hours (local) at which the tray label's meal switches when no meal is given.
MEAL_BY_HOUR = ((10, "Sn"), (15, "Ob"), (24, "Ve"))  # before 10:00 breakfast, before 15:00 lunch
MEAL_ALIASES = {"snidane": "Sn", "snídaně": "Sn", "obed": "Ob", "oběd": "Ob", "vecere": "Ve", "večeře": "Ve",
                "svacina": "Sv", "svačina": "Sv"}


@dataclass(frozen=True)
class MealComponent:
    """One recipe of a tray with its expected portion (training/build_meal_context.py).

    Separate from `Component` (the pipeline's type, English fields) so the pipeline keeps working
    unchanged. kj/bilkoviny_g are the kitchen's corrected values per portion; podil_kj is the share
    of the energy of the returned set (sums to 1)."""

    receptura: str
    kategorie: str  # polevka|maso|priloha|zelenina|smisene|pecivo|balene|napoj|ovoce|omacka
    forma: str  # tekute|hromada|kusy|celek|balene
    gramy_norma: float | None
    gramy_zdroj: str  # nazev|doplneni|norma|suroviny|odhad (where the number comes from)
    kj: float
    bilkoviny_g: float
    podil_kj: float
    prompt: str
    jidlo: str = ""  # menu meal code (Př / V2 ride on the Sn / Ve tray of diet 9)
    poznamka: str = ""
    gramy_min: float | None = None  # uncertainty of gramy_norma by source (not calibrated)
    gramy_max: float | None = None
    nadoba: str = ""  # bowl | cup | small bowl | plate | portion pack | loose on the tray | ...


_CONTEXT_COLS = (
    "datum", "den", "jidlo", "podnos", "dieta", "receptura", "kategorie", "forma",
    "gramy_norma", "gramy_min", "gramy_max", "gramy_zdroj", "gramy_suroviny", "nadoba",
    "kj", "bilkoviny_g", "sacharidy_g", "tuky_g", "podil_kj", "prompt", "foto", "poznamka",
)
_context_source: str = "none"


def _load_context_from_iris() -> list[dict[str, str]] | None:
    try:
        from app.config import iris_connection

        conn = iris_connection()
        try:
            cur = conn.cursor()
            cur.execute(f"SELECT {', '.join(_CONTEXT_COLS)} FROM Kitchen.MealContext")
            rows = [
                {col: ("" if val is None else str(val)) for col, val in zip(_CONTEXT_COLS, r)}
                for r in cur.fetchall()
            ]
            return rows or None
        finally:
            conn.close()
    except Exception:
        return None


_context_cache: list[dict[str, str]] | None = None
_context_retry_at = 0.0
_IRIS_RETRY_SECONDS = 60.0


def _context_rows() -> list[dict[str, str]]:
    """Kitchen.MealContext from IRIS, else the csv. The csv fallback is not final: IRIS may only have
    been unreachable when the process started, so it is asked again after a minute."""
    global _context_source, _context_cache, _context_retry_at
    if _context_cache is not None and (_context_source == "iris" or time.monotonic() < _context_retry_at):
        return _context_cache
    iris_rows = _load_context_from_iris()
    if iris_rows:
        _context_source, _context_cache = "iris", iris_rows
        return iris_rows
    _context_retry_at = time.monotonic() + _IRIS_RETRY_SECONDS
    if _context_cache is None:
        if CONTEXT_CSV.exists():
            with CONTEXT_CSV.open(encoding="utf-8") as fh:
                _context_source, _context_cache = "csv", list(csv.DictReader(fh))
        else:
            _context_source, _context_cache = "none", []
    return _context_cache


def _reset_context() -> None:
    global _context_source, _context_cache, _context_retry_at
    _context_source, _context_cache, _context_retry_at = "none", None, 0.0


_context_rows.cache_clear = _reset_context  # type: ignore[attr-defined]  # same call as the lru_cache it replaced


def context_size() -> int:
    """Rows of the meal context table this process can read; 0 when unavailable (GET /health)."""
    return len(_context_rows())


def context_source() -> str:
    """Where meal context rows were loaded from: 'iris', 'csv', or 'none'."""
    _context_rows()
    return _context_source


def meal_now(now: datetime | None = None) -> str:
    hour = (now or datetime.now()).hour
    return next(meal for limit, meal in MEAL_BY_HOUR if hour < limit)


def _norm_meal(jidlo: str | None, now: datetime | None) -> str:
    if not jidlo:
        return meal_now(now)
    key = jidlo.strip()
    return MEAL_ALIASES.get(key.lower(), key[:1].upper() + key[1:2].lower() if len(key) == 2 else key)


def meal_context(datum: str | date | None = None, jidlo: str | None = None, dieta: str | int | None = None,
                 now: datetime | None = None) -> list[MealComponent]:
    """Components on the tray with label (datum, jidlo, dieta), largest energy first.

    Defaults: datum = today, jidlo from the clock (MEAL_BY_HOUR), dieta from the label: "2" means
    menu diet 4 (same dishes, other bread: bread prompts become generic); diet 9 brings its second
    meal along (Sn + Př, Ve + V2). An unknown/missing diet returns the union of the meal's recipes
    over diets 3/4/9, one entry per prompt (variants of one dish keep the lowest diet's values).
    Unknown date or a missing table -> [] (no context, the caller falls back to no closed set)."""
    day = (datum or (now or datetime.now()).date())
    day = day.isoformat() if isinstance(day, date) else str(day)
    meal = _norm_meal(jidlo, now)
    label = str(dieta).strip() if dieta is not None else ""
    diet = LABEL_TO_MENU_DIET.get(label, label)
    rows = [r for r in _context_rows() if r["datum"] == day and r["podnos"] == meal]
    known = diet in MENU_DIETS
    if known:
        rows = [r for r in rows if r["dieta"] == diet]
    else:
        seen: set[str] = set()
        merged = []
        for r in sorted(rows, key=lambda r: r["dieta"]):
            if r["prompt"] not in seen:
                seen.add(r["prompt"])
                merged.append(r)
        rows = merged
    total = sum(_f(r["kj"]) for r in rows) or 1.0
    out = []
    for r in rows:
        prompt, note = r["prompt"], r["poznamka"]
        if label == "2" and r["kategorie"] == "pecivo":  # CTI-ME.txt: label 2 = diet 4 with other bread
            prompt, note = "bread slices or bread roll", f"štítek 2: pečivo se liší od diety 4; {note}"
        if not known:
            note = f"neznámá dieta: sjednocení diet 3/4/9 (hodnoty diety {r['dieta']}); {note}"
        out.append(_component(r, total, prompt, note))
    return sorted(out, key=lambda c: -c.kj)


def _opt(x: str | None) -> float | None:
    return _f(x) if x else None


def _component(r: dict[str, str], total_kj: float, prompt: str | None = None, note: str | None = None) -> MealComponent:
    return MealComponent(
        receptura=r["receptura"], kategorie=r["kategorie"], forma=r["forma"],
        gramy_norma=_opt(r["gramy_norma"]), gramy_zdroj=r["gramy_zdroj"],
        kj=_f(r["kj"]), bilkoviny_g=_f(r["bilkoviny_g"]), podil_kj=round(_f(r["kj"]) / (total_kj or 1.0), 4),
        prompt=r["prompt"] if prompt is None else prompt, jidlo=r["jidlo"],
        poznamka=r["poznamka"] if note is None else note,
        gramy_min=_opt(r.get("gramy_min")), gramy_max=_opt(r.get("gramy_max")), nadoba=r.get("nadoba", ""),
    )


def components_for_recipes(recipes: list[Any]) -> list[MealComponent | None]:
    """Context rows for the tray recipes another module already has (app.tray.menu.Recipe, dicts with
    name/receptura, or bare names), matched by recipe name and, when known, the nearest energy
    (one recipe can be 1 or 2 pieces on different days). No match -> None at that position."""
    by_name: dict[str, list[dict[str, str]]] = {}
    for r in _context_rows():
        by_name.setdefault(r["receptura"], []).append(r)
    rows: list[dict[str, str] | None] = []
    for rec in recipes:
        if isinstance(rec, str):
            name, kj = rec, None
        elif isinstance(rec, dict):
            name, kj = rec.get("name") or rec.get("receptura") or "", rec.get("energy_kj", rec.get("kj"))
        else:
            name = getattr(rec, "name", None) or getattr(rec, "receptura", None) or getattr(rec, "recipe", "")
            kj = getattr(rec, "energy_kj", getattr(rec, "kj", None))
        cands = by_name.get(name, [])
        if cands and kj is not None:
            cands = sorted(cands, key=lambda r: abs(_f(r["kj"]) - float(kj)))
        rows.append(cands[0] if cands else None)
    total = sum(_f(r["kj"]) for r in rows if r) or 1.0
    return [_component(r, total) if r else None for r in rows]


# What counts as "left" differs by form. Shown to every estimator (hosted VLM, local LLM, our model).
FORM_RULES_EN: dict[str, str] = {
    "tekute": "liquid in a bowl/cup: judge the level against BEFORE. Bowls widen upward, so half the depth is "
              "less than half the volume. A film or a few drops = 0.",
    "hromada": "heap on a plate: compare area AND height against BEFORE. Food pushed aside, mashed or spread "
               "looks bigger than it is. Sauce smears = 0.",
    "kusy": "pieces or slices: count whole and partial pieces against BEFORE.",
    "celek": "one whole item: untouched = 1.0; only core, peel or stone left = 0.0; otherwise the share left.",
    "balene": "portion pack: judge by the visible content: unopened = 1.0; opened and empty = 0.0; opened and "
              "partly used = share left. The wrapper is not food.",
}
# By category. Bread: label 2 trays carry the diet 4 menu with other bread (CTI-ME.txt), and on both such
# photos the menu's toast / rolls were two slices of bread. Without this rule the prompt's general "item
# swapped -> confidence low" sends every such breakfast to the nurse.
CATEGORY_RULES_EN: dict[str, str] = {
    "pecivo": "bread and rolls: the kitchen often serves another kind than the menu names (slices instead of a "
              "roll, rye instead of toast). Judge the bread that is on the tray as this item; the swap alone is "
              "no reason for low confidence.",
}
SPECIAL_RULES_EN: list[tuple[str, str]] = [  # (regex on recipe name, rule) added when such an item is on the tray
    (r"krémov|jemná", "cream soup is opaque: only the surface level in the bowl counts, not what you see inside."),
    (r"salát", "salad: dressing or brine left in the bowl is NOT leftover food; judge the vegetables only."),
    (r"rizot|nákyp|žemlovk|špecle s |těstovinový salát",
     "mixed dish (e.g. risotto) is ONE item: do not split it into rice, meat and vegetables."),
    (r"frikas|guláš|perkelt|svíčkov|omáčk",
     "meat in sauce is ONE item (meat + sauce together); leftover sauce alone counts by its share."),
]


KATEGORIE_EN = {"polevka": "soup", "maso": "meat", "priloha": "side dish", "zelenina": "vegetables",
                "smisene": "mixed dish", "pecivo": "bread", "balene": "packaged/cold item", "napoj": "drink",
                "ovoce": "fruit", "omacka": "sauce"}
FORMA_EN = {"tekute": "liquid", "hromada": "heap", "kusy": "pieces", "celek": "one whole item",
            "balene": "portion pack"}


def _grams_en(c: MealComponent) -> str:
    if c.gramy_norma is None:
        return "normal portion unknown"
    src = {"nazev": "declared weight", "doplneni": "stated by the kitchen", "norma": "kitchen norm",
           "suroviny": "estimated from ingredients", "odhad": "rough estimate"}.get(c.gramy_zdroj, c.gramy_zdroj)
    fmt = ".1f" if c.gramy_norma < 20 else ".0f"
    rng = (f", likely {c.gramy_min:{fmt}}-{c.gramy_max:{fmt}} g"
           if c.gramy_min is not None and c.gramy_max is not None else "")
    return f"normal portion ~{c.gramy_norma:{fmt}} g ({src}{rng})"


def component_line_en(c: MealComponent, energy: bool = True) -> str:
    """'risotto with pork, ... (Czech: rizoto ...) - mixed dish, heap, plate; normal portion ~417 g (...)'.
    energy=False leaves out the energy share (for estimators that must not see nutrients)."""
    line = (f"{c.prompt} (Czech: {c.receptura.lstrip('* ')}) - {KATEGORIE_EN.get(c.kategorie, c.kategorie)}, "
            f"{FORMA_EN.get(c.forma, c.forma)}, {c.nadoba or 'plate'}; {_grams_en(c)}")
    return line + (f"; {round(100 * c.podil_kj)} % of the tray's energy" if energy else "")


def rules_en(components: list[MealComponent | None]) -> list[str]:
    """What counts as left for the forms, categories and special dishes among the (matched) components."""
    present = [c for c in components if c is not None]
    rules = [FORM_RULES_EN[f] for f in dict.fromkeys(c.forma for c in present) if f in FORM_RULES_EN]
    rules += [CATEGORY_RULES_EN[k] for k in dict.fromkeys(c.kategorie for c in present) if k in CATEGORY_RULES_EN]
    special = [rule for c in present for pattern, rule in SPECIAL_RULES_EN
               if re.search(pattern, c.receptura.lower())]
    return rules + list(dict.fromkeys(special))


def context_block(components: list[MealComponent | None], names: list[str] | None = None) -> str:
    """The tray's components as a short English text block for any vision-language model.

    One numbered line per component in the given order (numbers match the caller's item list):
    description, form, container, normal portion with its source and range, energy share; then the
    leftover rules for the forms present. `names` labels unmatched (None) items. Empty input -> ""."""
    if not components or all(c is None for c in components):
        return ""
    lines = []
    for i, c in enumerate(components, 1):
        if c is None:
            label = (names[i - 1] if names and i <= len(names) else "item").lstrip("* ")
            lines.append(f"{i}. {label}: not in the kitchen context table")
        else:
            lines.append(f"{i}. {component_line_en(c)}")
    rules = [f"- {r}" for r in rules_en(components)]
    nl = "\n"
    return (f"Meal context from the hospital kitchen (closed set: only these items are on the tray):{nl}"
            f"{nl.join(lines)}{nl}What counts as left:{nl}{nl.join(rules)}{nl}")
