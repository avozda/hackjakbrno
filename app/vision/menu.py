"""Hospital menu: (date, meal, diet) -> components on the tray with nutrients per portion.

The closed set of recipes is what makes the vision task tractable: the model only has to tell
2-5 known components apart. Food form and expected container are derived from the recipe
name with keyword rules (Czech kitchen vocabulary); unknown names fall back to "plate/kase".
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "hack-jak-brno-kolik-toho-pacient-snedl"
RECIPES_CSV = DATA_DIR / "nutricni-hodnoty-receptury-doplnene.csv"

# label diet -> menu diet column (CTI-ME.txt: label "dieta 2" matches menu diet 4)
LABEL_TO_MENU_DIET = {"2": "4"}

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
            return form, container, prompt
    return "kase", "plate", "food"


def _f(x: str) -> float:
    return float(x.replace(",", ".")) if x else 0.0


@lru_cache(maxsize=1)
def _rows() -> list[dict[str, str]]:
    with RECIPES_CSV.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def components(date: str, meal: str, label_diet: str) -> list[Component]:
    """Components for a tray label. date 'YYYY-MM-DD', meal 'Sn'|'Ob'|'Ve'|..., diet from the label."""
    diet = LABEL_TO_MENU_DIET.get(label_diet, label_diet)
    out: list[Component] = []
    for r in _rows():
        if r["datum"] == date and r["jidlo"] == meal and r["dieta"] == diet:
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
