"""Dataset readers for training and evaluation.

FLIC (data/flic, CC BY 4.0): masks are RGB course maps; colours verified against
FLIC_grams.csv pixel counts (exact match):
    first course (50,183,250), second course (184,61,245), side dish (170,240,209), bread (250,250,55).
FNUSA (hack-jak-brno-kolik-toho-pacient-snedl/fotky): 14 full trays; portions annotated by hand
in training/annotations/fnusa_porce_*.json (box or polygon per recipe), cut out with SAM 2.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

REPO = Path(__file__).resolve().parents[1]
FLIC = REPO / "data" / "flic"
FNUSA_PHOTOS = REPO / "hack-jak-brno-kolik-toho-pacient-snedl" / "fotky"
FNUSA_ANN = sorted((REPO / "training" / "annotations").glob("fnusa_porce_*.json"))
CACHE = REPO / "data" / "cache"

FLIC_COLORS = {
    "First": (50, 183, 250),
    "Second": (184, 61, 245),
    "Side": (170, 240, 209),
    "Bread": (250, 250, 55),
}
# FLIC course -> our food form (first courses are pasta/rice/soup-like, second = protein dish)
MIXED_FROM = "2024-07-22"
FLIC_FORM = {"First": "sypke", "Second": "platek", "Side": "kase", "Bread": "kusy"}

Img = NDArray[np.uint8]
Mask = NDArray[np.bool_]


def read_rgb(path: Path) -> Img:
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(path)
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def flic_class_masks(path: Path) -> dict[str, Mask]:
    m = read_rgb(path)
    return {k: np.all(m == np.array(c, np.uint8), axis=-1) for k, c in FLIC_COLORS.items()}


def flic_rows() -> list[dict[str, str]]:
    with (FLIC / "FLIC_grams.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:  # the CSV header has a typo: Second_gull_*
        for k in list(r):
            if "gull" in k:
                r[k.replace("gull", "full")] = r.pop(k)
    return rows


def dino_grid(path: Path, side: int = 448) -> NDArray[np.float16]:
    """DINOv2-small patch grid of an image file, cached in data/cache/dino/."""
    from app.vision.food import patch_features

    p = CACHE / "dino" / f"{path.parent.name}__{path.stem}__{side}.npy"
    if p.exists():
        return np.load(p)
    g = patch_features(read_rgb(path), side).astype(np.float16)
    p.parent.mkdir(parents=True, exist_ok=True)
    np.save(p, g)
    return g


def flic_food_masks() -> Iterator[tuple[str, Path, Mask]]:
    """(key 'YYYY-MM-DD_xxxx_pre|post', image path, food mask) for every FLIC image."""
    for r in flic_rows():
        for img_dir, mask_dir, name in (
            ("full_images", "full_masks", r["Filename_full"]),
            ("left_images", "left_masks", r["Filename_left"]),
        ):
            img_p, m_p = FLIC / img_dir / name, FLIC / mask_dir / name
            if not img_p.exists() or not m_p.exists():
                continue
            masks = flic_class_masks(m_p)
            yield Path(name).stem, img_p, np.logical_or.reduce(list(masks.values()))


@dataclass
class FlicPair:
    key: str
    date: str
    course: str
    form: str
    grams_full: float
    grams_left: float
    mixed_plate: bool  # second course and side dish served on one plate (last week)
    full_img: Path
    left_img: Path
    full_mask: Path
    left_mask: Path


def flic_pairs() -> list[FlicPair]:
    """One item per tray and course with a weighed full portion (> 0 g)."""
    out: list[FlicPair] = []
    for r in flic_rows():
        both = r["Date"] >= MIXED_FROM  # paper: last week served second course + side on one plate
        for course in FLIC_COLORS:
            g_full = float(r[f"{course}_full_grams"] or 0)
            if g_full <= 0 or course == "Bread":
                continue  # bread is a fixed 50 g, not weighed before the meal
            out.append(FlicPair(
                key=f"{Path(r['Filename_full']).stem}_{course}", date=r["Date"], course=course,
                form=FLIC_FORM[course], grams_full=g_full, grams_left=float(r[f"{course}_left_grams"] or 0),
                mixed_plate=both and course == "Second",
                full_img=FLIC / "full_images" / r["Filename_full"], left_img=FLIC / "left_images" / r["Filename_left"],
                full_mask=FLIC / "full_masks" / r["Filename_full"], left_mask=FLIC / "left_masks" / r["Filename_left"],
            ))
    return out


@dataclass
class FnusaPortion:
    photo: str
    recipe: str
    name: str
    box: tuple[float, float, float, float]
    polygon: list[list[float]] | None


def fnusa_portions() -> dict[str, list[FnusaPortion]]:
    out: dict[str, list[FnusaPortion]] = {}
    for f in FNUSA_ANN:
        for ft in json.loads(f.read_text(encoding="utf-8"))["fotky"]:
            ps = out.setdefault(ft["foto"], [])
            for p in ft["porce"]:
                poly = p.get("polygon")
                if poly:
                    xs, ys = [q[0] for q in poly], [q[1] for q in poly]
                    box = (min(xs), min(ys), max(xs), max(ys))
                else:
                    box = tuple(float(v) for v in p["box"])  # type: ignore[assignment]
                ps.append(FnusaPortion(ft["foto"], p.get("receptura", ""), p.get("nazev", ""), box, poly))
    return out


def fnusa_portion_masks(photo: str) -> tuple[Img, list[tuple[FnusaPortion, Mask]]]:
    """Image and one SAM 2 mask per annotated portion (cached as PNG in data/cache/fnusa_masks)."""
    from app.vision.containers import sam_boxes

    img = read_rgb(FNUSA_PHOTOS / photo)
    portions = fnusa_portions()[photo]
    cdir = CACHE / "fnusa_masks" / Path(photo).stem
    paths = [cdir / f"{i:02d}.png" for i in range(len(portions))]
    if all(p.exists() for p in paths):
        masks = [cv2.imread(str(p), cv2.IMREAD_GRAYSCALE) > 0 for p in paths]
    else:
        masks = sam_boxes(img, [p.box for p in portions])
        for p, m in zip(portions, masks):
            if p.polygon:  # the hand polygon bounds SAM, SAM sharpens the polygon's edges
                poly = np.zeros(m.shape, np.uint8)
                cv2.fillPoly(poly, [np.asarray(p.polygon, np.int32)], 1)
                m &= cv2.dilate(poly, np.ones((25, 25), np.uint8)).astype(bool)
        cdir.mkdir(parents=True, exist_ok=True)
        for p, m in zip(paths, masks):
            cv2.imwrite(str(p), m.astype(np.uint8) * 255)
    return img, list(zip(portions, masks))


def fnusa_food_masks() -> Iterator[tuple[str, Path, Mask]]:
    for photo in sorted(fnusa_portions()):
        _, pm = fnusa_portion_masks(photo)
        yield Path(photo).stem, FNUSA_PHOTOS / photo, np.logical_or.reduce([m for _, m in pm])
