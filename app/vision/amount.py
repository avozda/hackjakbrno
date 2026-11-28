"""Stage 4: how much of a component is left, r = mass_after / mass_before (0..1).

Baseline A: r = area_after / area_before (areas in the container's canonical frame).
Learned:    LightGBM on pair features (training/train_amount.py). Area alone misses thickness:
            a mash that gets spread keeps its area while losing mass, a meat slice that gets
            cut loses area roughly in proportion. The model learns that per food form.
"""

from __future__ import annotations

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
MODEL_PATH = REPO_ROOT / "models" / "amount_lgbm.txt"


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


def area_ratio(o: PairObs) -> float:
    if o.area_before <= 0:
        return 0.0
    return float(np.clip(o.area_after / o.area_before, 0.0, 1.5))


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


def soup_remaining(o: PairObs) -> tuple[float, str]:
    b, src = soup_bottom()
    return soup_share(area_ratio(o), b), f"soup_b{b:.2f}_{src}"


def remaining(o: PairObs) -> tuple[float, str]:
    """(r, method). Falls back to the area ratio when no trained model is present."""
    if o.area_after <= 0:
        return 0.0, "empty"
    b = _booster()
    if b is None:
        return min(area_ratio(o), 1.0), "area_ratio"
    r = float(b.predict(features(o)[None])[0])
    return float(np.clip(r, 0.0, 1.0)), "lgbm"
