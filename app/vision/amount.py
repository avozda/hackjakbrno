"""Stage 4: how much of a component is left, r = mass_after / mass_before (0..1).

Baseline A: r = area_after / area_before (areas in the container's canonical frame).
Learned:    LightGBM on pair features (training/train_amount.py). Area alone misses thickness:
            a mash that gets spread keeps its area while losing mass, a meat slice that gets
            cut loses area roughly in proportion. The model learns that per food form.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

from app.vision.geometry import Mask
from app.vision.models import REPO_ROOT

FORMS = ("kusy", "platek", "kase", "sypke", "tekute", "celek")
CONTAINERS = ("plate", "bowl", "box", "cup")
# One switch for the regressor weights: VISION_AMOUNT_MODEL = file name in models/ (or a path).
# Default stays models/amount_lgbm.txt (the weighed-check rehearsal runs on it).
def _model_path(v: str) -> Path:
    return Path(v) if ("/" in v or "\\" in v) else REPO_ROOT / "models" / v


MODEL_PATH = _model_path(os.environ.get("VISION_AMOUNT_MODEL", "amount_lgbm_v2.txt"))


@dataclass
class PairObs:
    """Everything stage 4 sees about one component in the before/after photos."""

    form: str
    container: str
    area_before: float  # fraction of container disc (or of image if no container geometry)
    area_after: float
    feat_before: NDArray[np.float32] | None = None  # mean DINOv2 feature inside the mask
    feat_after: NDArray[np.float32] | None = None
    pieces_before: int = 1
    pieces_after: int = 0
    tex_before: float = 0.0  # std of gray inside the mask (texture / thickness cue)
    tex_after: float = 0.0
    # Optional monocular 3D depth volume & height above container plane (app.vision.depth).
    vol_before: float = 0.0
    vol_after: float = 0.0
    height_before: float = 0.0
    height_after: float = 0.0


def area_ratio(o: PairObs) -> float:
    if o.area_before <= 0:
        return 0.0
    return float(np.clip(o.area_after / o.area_before, 0.0, 1.5))


def depth_volume_ratio(o: PairObs) -> float | None:
    if o.vol_before <= 1e-4:
        return None
    return float(np.clip(o.vol_after / o.vol_before, 0.0, 1.5))


def n_pieces(mask: Mask, min_px: int = 30) -> int:
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    return int((stats[1:, cv2.CC_STAT_AREA] >= min_px).sum())


def texture(gray: NDArray[np.uint8], mask: Mask) -> float:
    return float(gray[mask].std()) if mask.sum() > 10 else 0.0


# Absolute areas are left out on purpose: their scale depends on camera distance and container,
# which differ between FLIC (fixed camera) and phone photos. Only scale-free features go in.
FEATURE_NAMES = (
    ["ratio", "log_ratio", "cos_sim", "feat_shift",
     "pieces_before", "pieces_after", "tex_ratio", "tex_after"]
    + [f"form_{f}" for f in FORMS]
    + [f"cont_{c}" for c in CONTAINERS]
)


def features(o: PairObs) -> NDArray[np.float32]:
    r = area_ratio(o)
    if o.feat_before is not None and o.feat_after is not None and o.area_after > 0:
        fb, fa = o.feat_before, o.feat_after
        cos = float(fb @ fa / (np.linalg.norm(fb) * np.linalg.norm(fa) + 1e-6))
        shift = float(np.linalg.norm(fa - fb) / (np.linalg.norm(fb) + 1e-6))
    else:
        cos, shift = 0.0, 1.0
    tex_ratio = o.tex_after / (o.tex_before + 1e-6) if o.area_after > 0 else 0.0
    v = [r, np.log(r + 0.01), cos, shift, o.pieces_before, o.pieces_after, tex_ratio, o.tex_after]
    v += [float(o.form == f) for f in FORMS]
    v += [float(o.container == c) for c in CONTAINERS]
    return np.asarray(v, np.float32)


def _booster():  # type: ignore[no-untyped-def]
    return _load_booster(MODEL_PATH)  # module global, so evaluation can point it at another model


@lru_cache(maxsize=4)
def _load_booster(path: Path):  # type: ignore[no-untyped-def]
    import lightgbm as lgb

    return lgb.Booster(model_file=str(path)) if path.exists() else None


SOUP_PATH = REPO_ROOT / "models" / "soup.json"
# Bowl = truncated cone seen from above. The liquid surface radius r (relative to the served
# level) shrinks linearly with depth down to the bottom radius b, and the volume between bottom
# and level grows with r^3 - b^3, so  share_left = (r^3 - b^3) / (1 - b^3),  r = sqrt(A_after / A_before).
# b = 0 is a cone to a point (share = A^1.5). Default b = 0.72 is the same unverified guess as the
# synthetic generator (projects/syntetika_po.py, s_min); training/fit_soup.py fits b on the real bowl.
SOUP_DEFAULT_BOTTOM = 0.72


def soup_bottom() -> tuple[float, str]:
    """Bottom/level radius ratio b. Priority: env VISION_SOUP_BOTTOM, models/soup.json, default."""
    import json
    import os

    if os.environ.get("VISION_SOUP_BOTTOM"):
        return _valid_bottom(float(os.environ["VISION_SOUP_BOTTOM"]), "VISION_SOUP_BOTTOM"), "env"
    if SOUP_PATH.exists():
        return _valid_bottom(float(json.loads(SOUP_PATH.read_text(encoding="utf-8"))["bottom"]), str(SOUP_PATH)), "calibrated"
    return SOUP_DEFAULT_BOTTOM, "default"


def _valid_bottom(b: float, source: str) -> float:
    """b = 1 (a cylinder seen from above carries no level information) divides by zero and
    b > 1 would report every bowl as untouched, so both are configuration errors."""
    if not 0.0 <= b < 1.0:
        raise ValueError(f"soup bottom/level radius ratio must be in [0, 1), got {b} from {source}")
    return b


def soup_share(area_ratio_: float, b: float) -> float:
    b = _valid_bottom(b, "soup_share")
    r = float(np.sqrt(max(0.0, min(area_ratio_, 1.0))))
    return float(np.clip((r**3 - b**3) / (1 - b**3), 0.0, 1.0))


def liquid_model(img: NDArray[np.uint8], seed: Mask) -> tuple[NDArray[np.float32], float] | None:
    """Colour of a soup surface from the pixels the food head marked on it (Lab median) and a
    distance threshold from their spread. None when there are too few seed pixels."""
    if int(seed.sum()) < 50:
        return None
    lab = cv2.cvtColor(img, cv2.COLOR_RGB2LAB).astype(np.float32)
    px = lab[seed]
    mu = np.median(px, axis=0)
    d = np.linalg.norm(px - mu, axis=1)
    return mu.astype(np.float32), float(np.clip(1.5 * np.quantile(d, 0.9), 10.0, 35.0))


def liquid_surface(img: NDArray[np.uint8], region: Mask, model: tuple[NDArray[np.float32], float]) -> Mask:
    """The soup surface: pixels of the surface colour inside the container, largest connected blob,
    holes (reflections, garnish) filled. On FNUSA bowls the food head covers only patches of a
    uniform liquid (FLIC has no soup), so its mask area is noise, not the level."""
    mu, thr = model
    lab = cv2.cvtColor(img, cv2.COLOR_RGB2LAB).astype(np.float32)
    cand = (np.linalg.norm(lab - mu, axis=2) < thr) & region
    k = max(3, int(0.01 * max(img.shape[:2])) | 1)
    cand = cv2.morphologyEx(cand.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, lab_cc, stats, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
    if n <= 1:
        return np.zeros(region.shape, bool)
    big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    blob = (lab_cc == big).astype(np.uint8)
    cnts, _ = cv2.findContours(blob, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(blob)
    cv2.drawContours(filled, cnts, -1, 1, thickness=-1)
    return filled.astype(bool) & region


def soup_curve() -> list[tuple[float, float]] | None:
    """Empirical monotonic calibration curve [(area_ratio, volume_share), ...] from models/soup.json."""
    import json

    if os.environ.get("VISION_SOUP_BOTTOM") or not SOUP_PATH.exists():
        return None
    data = json.loads(SOUP_PATH.read_text(encoding="utf-8"))
    pts = data.get("curve")
    if not isinstance(pts, list) or len(pts) < 2:
        return None
    parsed = sorted((float(x), float(y)) for x, y in pts)
    return parsed


def soup_remaining(o: PairObs) -> tuple[float, str]:
    ar = area_ratio(o)
    curve = soup_curve()
    if curve is not None:
        xs = [p[0] for p in curve]
        ys = [p[1] for p in curve]
        return float(np.clip(np.interp(ar, xs, ys), 0.0, 1.0)), "soup_curve_calibrated"
    b, src = soup_bottom()
    return soup_share(ar, b), f"soup_b{b:.2f}_{src}"


def remaining(o: PairObs) -> tuple[float, str]:
    """(r, method). Falls back to the area ratio when no trained model is present.
    When monocular 3D volume is measured on a heap (sypke/kase), blends 3D volume ratio with 2D."""
    if o.area_after <= 0:
        return 0.0, "empty"
    b = _booster()
    if b is None:
        r, method = min(area_ratio(o), 1.0), "area_ratio"
    else:
        r, method = float(np.clip(float(b.predict(features(o)[None])[0]), 0.0, 1.0)), "lgbm"
    vr = depth_volume_ratio(o)
    if vr is not None and o.form in ("sypke", "kase"):
        r = float(np.clip(0.65 * r + 0.35 * min(vr, 1.0), 0.0, 1.0))
        method = f"{method}+depth"
    return r, method


# ---------------------------------------------------------------------------------------------
# Layer AFTER the estimator. Whatever produced the raw remaining share (this LightGBM, the plain
# area ratio, a local or hosted VLM), the same form rules and the same interval calibration apply.
# Inputs: raw share, forma (status/odhad.md: tekute|hromada|kusy|celek|balene), the source name and,
# when the local pipeline measured it, the geometry (PairObs). Only the regressor's FEATURES live
# inside the regressor; everything here works on any source.
# ---------------------------------------------------------------------------------------------

FORMY = ("tekute", "hromada", "kusy", "celek", "balene")
# old per-regressor form (menu.classify / FLIC) -> forma of the shared interface
_OLD_TO_FORMA = {"sypke": "hromada", "kase": "hromada", "platek": "kusy", "kusy": "kusy",
                 "tekute": "tekute", "celek": "celek"}
# Fallback until menu.meal_context delivers `forma`: portion packs (butter, jam, yoghurt...) by name.
_PACKED = r"máslo|maslo|flora|džem|dzem|\bmed\b|jogurt|puding|přesnídáv|presnidav|lučina|lucina|paštik|pastik|tavený|taveny|portion|butter|jam\b|yog"
_SALAD = r"salát|salat|salad"


def forma_of(recipe: str, old_form: str, forma: str | None = None) -> str:
    """Interface forma: the menu's own value when present, else a name rule, else the old form."""
    import re

    if forma in FORMY:
        return forma  # type: ignore[return-value]
    name = recipe.lower()
    if re.search(_PACKED, name):
        return "balene"
    return _OLD_TO_FORMA.get(old_form, "hromada")


def is_salad(recipe: str) -> bool:
    import re

    return bool(re.search(_SALAD, recipe.lower()))


@dataclass
class Estimate:
    """Remaining share with an ~80 % interval. remaining None = not determined (the nurse decides)."""

    remaining: float | None
    lo: float | None
    hi: float | None
    confidence: str  # ok | nizka | neurceno
    method: str


# Packaged portion (butter, jam, yoghurt): eaten or not, never "37 %". From the geometry:
# gone -> eaten, the same look and size -> untouched, clearly changed (opened, squeezed) -> eaten,
# anything in between -> not determined. Thresholds are a guess: FNUSA has no after photos of packs.
PACK_SAME_RATIO = (0.8, 1.25)
PACK_SAME_COS = 0.9
PACK_OPEN_COS = 0.75
PACK_EMPTY_RATIO = 0.25  # food area after / before below this = emptied
PACK_FULL_RATIO = 1.0  # opened and showing at least the closed pack's food area = content still there


def packaged(raw: float | None, obs: PairObs | None) -> tuple[float | None, str]:
    if obs is not None:
        if obs.area_after <= 0:
            return 0.0, "balene_zmizelo"
        rt = obs.area_after / obs.area_before if obs.area_before > 0 else 0.0
        cos = _cos(obs)
        if cos is not None and PACK_SAME_RATIO[0] <= rt <= PACK_SAME_RATIO[1] and cos >= PACK_SAME_COS:
            return 1.0, "balene_netknuto"
        # opened is not eaten: the visible content decides. Little food left where the pack lay ->
        # eaten (scraped out, empty wrapper); at least as much food as the closed pack showed -> the
        # content is still there (opened, full); in between -> the nurse decides.
        if rt < PACK_EMPTY_RATIO:
            return 0.0, "balene_prazdne"
        if cos is not None and cos < PACK_OPEN_COS and rt >= PACK_FULL_RATIO:
            return 1.0, "balene_otevrene_plne"
        return None, "balene_neurceno"
    if raw is None:
        return None, "balene_neurceno"
    if raw <= 0.2:
        return 0.0, "balene_snedeno"
    if raw >= 0.8:
        return 1.0, "balene_netknuto"
    return None, "balene_neurceno"


def _cos(o: PairObs) -> float | None:
    if o.feat_before is None or o.feat_after is None:
        return None
    fb, fa = o.feat_before, o.feat_after
    return float(fb @ fa / (np.linalg.norm(fb) * np.linalg.norm(fa) + 1e-6))


# Salad with a dressing: the dressing left in the bowl is not leftover food. A thin low-texture
# remainder (much smoother than the served salad) below SALAD_DRESSING_MAX of the area counts as eaten.
SALAD_DRESSING_MAX = 0.25
SALAD_DRESSING_TEX = 0.5


def salad_dressing(r: float, obs: PairObs | None) -> tuple[float, bool]:
    if obs is None or obs.area_after <= 0 or obs.tex_before <= 0:
        return r, False
    if area_ratio(obs) <= SALAD_DRESSING_MAX and obs.tex_after / obs.tex_before <= SALAD_DRESSING_TEX:
        return 0.0, True
    return r, False


# Soup interval: the bottom/level radius ratio b of the FNUSA bowl is not calibrated
# (data/fnusa/kalibrace_misky is empty). The interval spans the plausible bowls.
SOUP_B_RANGE = (0.55, 0.85)

INTERVAL_PATH = REPO_ROOT / "models" / "amount_interval.json"
OK_WIDTH = 0.25  # interval narrower than this = "ok", else "nizka"


def pipeline_source() -> str:
    """Interval-table key of the local pipeline: residuals differ per regressor version."""
    return "pipeline_v2" if "v2" in MODEL_PATH.name else "pipeline"


def band(pred: float) -> str:
    return "lo" if pred < 0.1 else ("mid" if pred < 0.5 else "hi")


def _interval_table() -> dict[str, dict[str, list[float]]]:
    import json

    if INTERVAL_PATH.exists():
        return json.loads(INTERVAL_PATH.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
    return {}


def interval(pred: float, forma: str, source: str) -> tuple[float, float] | None:
    """80 % interval from calibrated residual quantiles (training/train_amount.py --calibrate)."""
    t = _interval_table()
    tab = t.get(source) or t.get("*")
    if not tab:
        return None
    for k in (f"{forma}|{band(pred)}", forma, f"*|{band(pred)}", "*"):
        if k in tab:
            q10, q90 = tab[k][0], tab[k][1]
            return float(np.clip(pred + q10, 0, 1)), float(np.clip(pred + q90, 0, 1))
    return None


# Area -> mass when the raw share is a visible-AREA ratio (plain area ratio, an estimator that reports
# visible area). A pile keeps its shape while shrinking, so mass ~ area^1.5. FLIC, ground-truth masks,
# out-of-fold: pasta 6.0 -> 4.7 % MAE with ^1.5, veg 9.8 -> 8.0 %, protein dish best at ^1.25 (11.2 ->
# 10.6 %). Dev end to end (own masks): area ratio 13.0 -> 10.4 %. Not applied to mass estimators (LightGBM
# is trained on weighed mass) or to soup (own bowl model).
AREA_EXPONENT = {"hromada": 1.5, "kusy": 1.25, "celek": 1.0}


def area_to_mass(r: float, forma: str) -> float:
    return float(np.clip(r, 0.0, 1.0)) ** AREA_EXPONENT.get(forma, 1.0)


def finalize(raw: float | None, forma: str, source: str, obs: PairObs | None = None,
             recipe: str = "", doubtful: bool = False, raw_is_area: bool = False) -> Estimate:
    """Form rules + interval over any estimator's raw remaining share. raw_is_area: the raw value is a
    visible-area ratio (converted to mass for piles), else it is already a mass share."""
    if raw is not None and raw_is_area and forma not in ("tekute", "balene"):
        raw = area_to_mass(raw, forma)
    if forma == "balene":
        r, how = packaged(raw, obs)
        if r is None:
            return Estimate(None, None, None, "neurceno", how)
        return Estimate(r, r, r, "nizka", how)  # rule thresholds unverified on real packs
    if raw is None:
        return Estimate(None, None, None, "neurceno", source)
    r, how = float(np.clip(raw, 0.0, 1.0)), source
    if forma == "tekute" and obs is not None:
        # the surface ratio measured by the pipeline -> volume through the bowl model
        ar = area_ratio(obs)
        lo, hi = soup_share(ar, SOUP_B_RANGE[1]), soup_share(ar, SOUP_B_RANGE[0])
        return Estimate(r, min(lo, r), max(hi, r), "ok" if hi - lo <= OK_WIDTH and not doubtful else "nizka", how)
    if is_salad(recipe):
        r2, hit = salad_dressing(r, obs)
        if hit:
            return Estimate(r2, 0.0, area_ratio(obs) if obs else r, "nizka", how + "+nalev")
    iv = interval(r, forma, source)
    if iv is None:
        return Estimate(r, None, None, "nizka", how)
    lo, hi = min(iv[0], r), max(iv[1], r)
    return Estimate(r, lo, hi, "ok" if hi - lo <= OK_WIDTH and not doubtful else "nizka", how)
