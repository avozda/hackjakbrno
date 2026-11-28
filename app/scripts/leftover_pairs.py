"""Shared pieces of the leftover evaluation: kitchen photos' items, eating scenarios, the labels file.

data/leftovers/labels.csv has one row per (pair, menu item). A pair is a before photo (one of the
14 kitchen photos) and an after photo (generated, or another real photo). `label_fraction_left`
is the ground truth after a human checked the after image; `usable=no` drops the whole pair.
"""

from __future__ import annotations

import csv
import random
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance

from app.config import ROOT
from app.tray.items import BREAD, COUNTABLE, SOUP, item_kind

DATA = ROOT / "hack-jak-brno-kolik-toho-pacient-snedl"
PHOTOS = DATA / "fotky"
OUT = ROOT / "data" / "leftovers"
AFTER_DIR = OUT / "after"
LABELS = OUT / "labels.csv"

FIELDS = ["pair_id", "scenario", "before", "after", "generator", "item_index", "recipe", "visual", "meal", "kind",
          "energy_kj", "protein_g", "carbs_g", "fat_g", "requested_fraction_left", "label_fraction_left", "usable",
          "comment"]

# Real kitchen photos with the same menu (different trays): "nothing eaten" pairs with real portion variation.
SAME_MENU = [("motion_photo_2281530810547353714.jpg", "motion_photo_1288807366546323529.jpg"),
             ("motion_photo_3480814956078859322.jpg", "motion_photo_5885195671811784862.jpg")]
# Different menus: the model should say same_tray=false.
WRONG_TRAY = [("motion_photo_3705982869118414522.jpg", "IMG-20261124-WA0013.jpg"),
              ("motion_photo_4924403541906347262.jpg", "motion_photo_2281530810547353714.jpg"),
              ("IMG-20261124-WA0016.jpg", "motion_photo_5405730499648529078.jpg")]


@dataclass
class Item:
    index: int
    recipe: str  # menu name (what production gives the model)
    visual: str  # what is actually on the tray (differs for swapped / extra items)
    meal: str
    kind: str
    energy_kj: float
    protein_g: float
    carbs_g: float
    fat_g: float

    def recipe_dict(self) -> dict:
        return {"meal": self.meal, "name": self.recipe, "energy_kj": self.energy_kj, "protein_g": self.protein_g,
                "carbs_g": self.carbs_g, "fat_g": self.fat_g}


def _f(v) -> float:
    return float(v) if v not in (None, "") else 0.0


def photo_items() -> dict[str, list[Item]]:
    """Menu items on each kitchen photo (fotky-parovani.csv; extra side dishes from the doplneni file)."""
    doplneni = list(csv.DictReader(open(DATA / "nutricni-hodnoty-doplneni.csv", encoding="utf-8")))
    out: dict[str, list[Item]] = defaultdict(list)
    for r in csv.DictReader(open(DATA / "fotky-parovani.csv", encoding="utf-8")):
        photo = r["foto"]
        if r["na_fotce"] in ("ano", "jine"):
            name, src = r["receptura"], r
        elif r["na_fotce"] == "navic":
            d = next((d for d in doplneni if d["datum"] == r["datum"] and d["dieta"] == r["jidelnicek_dieta"]
                      and d["jidlo"] == r["jidlo"]), None)
            if not d:
                continue
            name, src = d["receptura"], d
        else:
            continue
        out[photo].append(Item(len(out[photo]) + 1, name, r["na_fotce_popis"] or name, r["jidlo"], item_kind(name),
                               _f(src["energie_kj"]), _f(src["bilkoviny_g"]), _f(src["sacharidy_g"]),
                               _f(src["tuky_g"])))
    return dict(out)


def scenarios(items: list[Item], rng: random.Random) -> dict[str, list[float]]:
    """Eating scenarios -> fraction left per item."""
    n = len(items)
    out = {"none": [1.0] * n, "all": [0.0] * n, "half": [0.5] * n}
    solid = [i for i in items if i.kind != SOUP]
    if len(solid) >= 2:
        main = max(solid, key=lambda i: i.protein_g)
        out["protein_left"] = [1.0 if i is main else 0.0 for i in items]
    for kind, name in ((SOUP, "soup_only"), (BREAD, "bread_only")):
        if any(i.kind == kind for i in items) and any(i.kind != kind for i in items):
            out[name] = [0.0 if i.kind == kind else 1.0 for i in items]
            break
    out["random"] = [rng.choice([0.0, 0.25, 0.5, 0.75, 1.0]) for _ in items]
    if len(set(out["random"])) == 1:  # keep it mixed
        out["random"][0] = 0.0 if out["random"][0] else 1.0
    return out


def eat_instruction(item: Item, left: float) -> str:
    pct = round(left * 100)
    what = item.visual
    if left >= 0.999:
        return f"{what}: leave exactly as it is, untouched"
    if left <= 0.001:
        return {
            SOUP: f"{what}: the bowl is empty, only a thin film and a few drops remain",
            COUNTABLE: f"{what}: eaten; only the opened empty wrapper, peel or core remains (if any)",
            BREAD: f"{what}: eaten; only a few crumbs remain",
        }.get(item.kind, f"{what}: completely eaten; the plate area is empty with small realistic traces "
                         "(smears, crumbs)")
    return {
        SOUP: f"{what}: about {pct}% of the soup remains (the liquid level in the bowl is clearly lower)",
        COUNTABLE: f"{what}: partly eaten, about {pct}% of it remains (bitten or opened and partly used)",
        BREAD: f"{what}: about {pct}% of the bread remains (fewer pieces and/or a partly eaten piece)",
    }.get(item.kind, f"{what}: about {pct}% of the portion remains, the rest has been eaten; what is left looks "
                     "naturally disturbed (fork marks, pushed together)")


def edit_prompt(items: list[Item], fractions: list[float]) -> str:
    lines = "\n".join(f"- {eat_instruction(i, f)}" for i, f in zip(items, fractions))
    return f"""Edit this photo of a hospital meal tray so it shows the SAME tray after a patient has eaten.
Keep everything else identical: camera angle, framing, lighting, the tray, every plate, bowl, cup and package,
the white paper tag with its text, cutlery and the background. Only change the amount of food:
{lines}
Do not add any new food or objects. The result must look like an ordinary, unedited phone photo."""


def reshoot(im: Image.Image, seed: int) -> Image.Image:
    """Mimic a second photo of the same tray: small rotation, shift, zoom, perspective and exposure change."""
    import cv2

    rng = np.random.default_rng(seed)
    a = np.asarray(im.convert("RGB"))
    h, w = a.shape[:2]
    j = 0.03 * min(w, h)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = src + rng.uniform(-j, j, size=(4, 2)).astype(np.float32)
    m = cv2.getPerspectiveTransform(src, dst)
    angle, scale = rng.uniform(-4, 4), rng.uniform(0.95, 1.05)
    r = np.vstack([cv2.getRotationMatrix2D((w / 2, h / 2), angle, scale), [0, 0, 1]])
    out = cv2.warpPerspective(a, (r @ m).astype(np.float32), (w, h), borderMode=cv2.BORDER_REFLECT)
    pil = Image.fromarray(out)
    pil = ImageEnhance.Brightness(pil).enhance(rng.uniform(0.88, 1.12))
    pil = ImageEnhance.Contrast(pil).enhance(rng.uniform(0.9, 1.1))
    return ImageEnhance.Color(pil).enhance(rng.uniform(0.9, 1.1))


def rel(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT))


def read_labels(path: Path = LABELS) -> dict[str, list[dict]]:
    pairs: dict[str, list[dict]] = defaultdict(list)
    for r in csv.DictReader(open(path, encoding="utf-8")):
        pairs[r["pair_id"]].append(r)
    for rows in pairs.values():
        rows.sort(key=lambda r: int(r["item_index"]))
    return dict(pairs)


def write_labels(rows: list[dict], path: Path = LABELS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
