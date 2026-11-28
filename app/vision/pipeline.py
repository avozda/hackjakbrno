"""End-to-end analysis: before + after photo + menu components -> remaining share per component,
eaten energy and protein. See docs/model.md.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field

import cv2
import numpy as np
from numpy.typing import NDArray
from scipy.optimize import linear_sum_assignment

from app.vision import align, amount, components, containers, food, geometry
from app.vision.geometry import blur_score
from app.vision.menu import Component

Img = NDArray[np.uint8]
MAX_SIDE = 1280
KIND_OK = {
    "plate": {"plate", "free"},
    "bowl": {"bowl", "cup"},
    "cup": {"cup", "bowl", "box", "free"},
    "box": {"box", "cup", "free"},
}


@dataclass
class ComponentResult:
    recipe: str
    form: str
    container: str | None
    remaining: float | None  # 0..1, None = could not measure (nurse must estimate)
    eaten: float | None
    method: str
    energy_kj_eaten: float | None
    protein_g_eaten: float | None
    area_before: float = 0.0
    area_after: float = 0.0
    # "neurceno" = not measured (remaining is null, the nurse fills it in),
    # "nizka" = measured but doubtful or its ~80 % interval is wide, "ok" = narrow interval
    confidence: str = "ok"
    # ~80 % interval of `remaining` from calibrated residuals (amount.finalize); None = not calibrated
    remaining_lo: float | None = None
    remaining_hi: float | None = None
    forma: str = ""  # tekute | hromada | kusy | celek | balene (status/odhad.md)


@dataclass
class Analysis:
    components: list[ComponentResult]
    energy_kj_eaten: float
    protein_g_eaten: float
    energy_kj_served: float
    protein_g_served: float
    warnings: list[str] = field(default_factory=list)
    # eaten energy / protein with every measured component at its interval end (wider than an 80 %
    # interval of the sum); components without an interval count with their point value
    energy_kj_eaten_lo: float | None = None
    energy_kj_eaten_hi: float | None = None
    protein_g_eaten_lo: float | None = None
    protein_g_eaten_hi: float | None = None
    # Paired container boxes in full-photo coords (reused by hints.leftover_hints_and_crops to avoid
    # running Grounding DINO + SAM 2 twice).
    paired_boxes: list[dict[str, object]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def load_rgb(data: bytes) -> Img:
    arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if arr is None:
        raise ValueError("not an image")
    h, w = arr.shape[:2]
    s = MAX_SIDE / max(h, w)
    if s < 1:
        arr = cv2.resize(arr, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)


@dataclass
class _Crop:
    img: Img
    mask: NDArray[np.bool_]  # container mask inside the crop
    norm: float  # pixel area that counts as 1.0 (rim disc or container area)
    x0: int = 0  # crop origin in the full photo (used when M is None)
    y0: int = 0
    M: NDArray[np.float64] | None = None  # 2x3 affine full-photo -> rectified crop (if rectified)


def _rectify_enabled() -> bool:
    return os.environ.get("VISION_RECTIFY", "1").strip() != "0"


def _crop(img: Img, c: containers.Container, pad: float = 0.06) -> _Crop:
    if _rectify_enabled() and c.ellipse is not None and c.ellipse.a > 10 and c.ellipse.b > 10 and c.ellipse.ratio >= 0.35:
        r = geometry.CANON_R
        pad_r = round(r * (1.0 + pad))
        M = geometry.ellipse_to_circle(c.ellipse, r=r)
        M[:, 2] += (pad_r - r)
        size = 2 * pad_r
        warped = cv2.warpAffine(img, M, (size, size), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        m_dil = cv2.dilate(c.mask.astype(np.uint8), np.ones((15, 15), np.uint8))
        wmask = cv2.warpAffine(m_dil, M, (size, size), flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT).astype(bool)
        return _Crop(warped, wmask, float(np.pi * r * r), 0, 0, M)
    h, w = img.shape[:2]
    x0, y0, x1, y1 = c.box
    px, py = (x1 - x0) * pad, (y1 - y0) * pad
    X0, Y0, X1, Y1 = int(max(0, x0 - px)), int(max(0, y0 - py)), int(min(w, x1 + px)), int(min(h, y1 + py))
    m = cv2.dilate(c.mask.astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)[Y0:Y1, X0:X1]
    norm = float(np.pi * c.ellipse.a * c.ellipse.b) if c.ellipse else max(1.0, c.area)
    return _Crop(img[Y0:Y1, X0:X1], m, norm, X0, Y0)


def _carried_labels(
    lab_b: NDArray[np.int32], crb: _Crop, cra: _Crop, gshape: tuple[int, int], H: NDArray[np.float64]
) -> NDArray[np.int32]:
    """Before patch labels seen from the after crop's patch grid (through the tray homography)."""
    gh, gw = gshape
    ah, aw = cra.img.shape[:2]
    yy, xx = np.mgrid[0:gh, 0:gw]
    cx, cy = (xx + 0.5) * aw / gw, (yy + 0.5) * ah / gh
    if cra.M is not None:
        Ma_inv = cv2.invertAffineTransform(cra.M)
        ax = Ma_inv[0, 0] * cx + Ma_inv[0, 1] * cy + Ma_inv[0, 2]
        ay = Ma_inv[1, 0] * cx + Ma_inv[1, 1] * cy + Ma_inv[1, 2]
    else:
        ax, ay = cx + cra.x0, cy + cra.y0
    pts = np.stack([ax, ay], -1).reshape(-1, 1, 2)
    back = cv2.perspectiveTransform(pts.astype(np.float64), np.linalg.inv(H)).reshape(gh, gw, 2)
    bh, bw = crb.img.shape[:2]
    bgh, bgw = lab_b.shape
    if crb.M is not None:
        bx = crb.M[0, 0] * back[..., 0] + crb.M[0, 1] * back[..., 1] + crb.M[0, 2]
        by = crb.M[1, 0] * back[..., 0] + crb.M[1, 1] * back[..., 1] + crb.M[1, 2]
    else:
        bx, by = back[..., 0] - crb.x0, back[..., 1] - crb.y0
    gx = np.floor(bx / bw * bgw).astype(int)
    gy = np.floor(by / bh * bgh).astype(int)
    inside = (gx >= 0) & (gx < bgw) & (gy >= 0) & (gy < bgh)
    out = np.full((gh, gw), -1, np.int32)
    out[inside] = lab_b[gy[inside], gx[inside]]
    return out


def _food_grid(cr: _Crop) -> tuple[NDArray[np.float32], NDArray[np.bool_], NDArray[np.bool_]]:
    feats = food.patch_features(cr.img)
    gh, gw = feats.shape[:2]
    prob = food.food_prob_from_features(feats, cr.img.shape[:2])
    if os.environ.get("VISION_SAM_REFINE", "1").strip() != "0":
        pix = food.refine_food_mask(cr.img, prob, cr.mask, threshold=0.5)
    else:
        pix = (prob > 0.5) & cr.mask
    grid = cv2.resize(pix.astype(np.float32), (gw, gh), interpolation=cv2.INTER_AREA) > 0.5
    return feats, grid, pix


def _pixel_labels(grid_lab: NDArray[np.int32], pix: NDArray[np.bool_]) -> NDArray[np.int32]:
    up = cv2.resize(grid_lab.astype(np.float32), (pix.shape[1], pix.shape[0]), interpolation=cv2.INTER_NEAREST)
    lab = up.astype(np.int32)
    # food pixels that fall on a non-food patch take the nearest labelled patch
    if (pix & (lab < 0)).any() and (lab >= 0).any():
        _, idx = cv2.distanceTransformWithLabels((lab < 0).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        src = np.zeros(idx.max() + 1, np.int32)
        ys, xs = np.nonzero(lab >= 0)
        src[idx[ys, xs]] = lab[ys, xs]
        lab = np.where(lab >= 0, lab, src[idx])
    return np.where(pix, lab, -1)


def _item_prompts(comps: list[Component]) -> list[str] | None:
    """Menu items that are objects of their own (fruit, butter, yogurt...) are added to the
    detector prompt. Switch: VISION_ITEM_PROMPTS=1 (A/B on the dev split before it becomes default)."""
    if os.environ.get("VISION_ITEM_PROMPTS", "0") != "1":
        return None
    return [c.prompt for c in comps if not (c.container == "plate" and c.form != "celek") and c.form != "tekute"]


KIND_PENALTY = 3.0  # in SigLIP logit units; the detector's label is a hint, not a rule
EMPTY_PENALTY = 10.0  # SigLIP logits of one item over the containers of a FNUSA tray span ~10
RESERVED_PENALTY = 1000.0  # effectively forbidden: chosen only when nothing else is left (then dropped below)


def _assign_to_containers(
    img: Img, cs: list[containers.Container], comps: list[Component], food_mask: NDArray[np.bool_] | None = None
) -> dict[int, list[int]]:
    """container index -> component indices.

    Plate components may share a container (meat, side and veg on one plate). Every other
    component (soup, fruit, yogurt, butter...) is its own item: one-to-one Hungarian assignment on
    SigLIP similarity minus a penalty when the detected kind does not fit. Components left without
    a container are reported as not found instead of being squeezed into another one.
    """
    if not cs:
        return {}
    crops = [_crop(img, c).img for c in cs]
    s = components.siglip_scores(crops, [c.prompt for c in comps])  # containers x comps
    if food_mask is None:
        food_mask = food.food_prob(img) > 0.5
    has_food = [float(food_mask[c.mask].mean()) > 0.05 if c.mask.any() else False for c in cs]
    cost = -s.copy()
    for i, c in enumerate(cs):
        for j, comp in enumerate(comps):
            if c.kind not in KIND_OK.get(comp.container, {c.kind}):
                cost[i, j] += KIND_PENALTY
            if not has_food[i]:
                # this runs on the BEFORE photo: a served item shows food, an empty tray compartment
                # (detected as "cup"/"box") does not. A penalty, not a ban: the food head may miss
                # a closed package, and then the empty-looking container is still the best guess.
                cost[i, j] += EMPTY_PENALTY
    out: dict[int, list[int]] = {}
    shared = [j for j, c in enumerate(comps) if c.container == "plate" and c.form != "celek"]
    single = [j for j in range(len(comps)) if j not in shared]
    if shared:
        # A plate holding food is kept for the plate components. It is taken out of the items'
        # assignment up front: SigLIP scores the big plate crop high for any prompt, so an item
        # (butter) used to win the plate, got dropped below and stayed "not found" while its own
        # blob was free.
        for i, c in enumerate(cs):
            if c.kind == "plate" and has_food[i]:
                for j in single:
                    if "plate" not in KIND_OK.get(comps[j].container, set()):
                        cost[i, j] += RESERVED_PENALTY
    # 1) items with a container of their own (soup, fruit, yogurt, butter...): one-to-one
    if single:
        rows, cols = linear_sum_assignment(cost[:, single])
        for r, c in zip(rows, cols):
            comp = comps[single[c]]
            if shared and cs[r].kind == "plate" and "plate" not in KIND_OK.get(comp.container, set()):
                continue  # a plate is kept for the plate components; this item stays "not found"
            out.setdefault(int(r), []).append(single[c])
    # 2) plate components: spread over the remaining plate-like containers that hold food (one
    #    course per plate where there are enough plates, as in canteens), share a plate otherwise
    if shared:
        plates = [i for i in range(len(cs)) if i not in out and cs[i].kind in ("plate", "bowl") and has_food[i]]
        if not plates:
            plates = [i for i in range(len(cs)) if i not in out] or list(range(len(cs)))
        sub = cost[np.ix_(plates, shared)]
        rows, cols = linear_sum_assignment(sub)
        placed = set()
        for r, c in zip(rows, cols):
            out.setdefault(plates[r], []).append(shared[c])
            placed.add(c)
        for c in range(len(shared)):  # more components than plates: join the best plate
            if c not in placed:
                out.setdefault(plates[int(np.argmin(sub[:, c]))], []).append(shared[c])
    return out


ESTIMATOR = os.environ.get("VISION_ESTIMATOR", "pipeline")  # pipeline | food_r1
# How containers are paired across the two photos: "content" (what they hold, position only as a
# hint) or "position" (tray homography / relative position, the earlier method)
PAIRING = os.environ.get("VISION_PAIRING", "content")
MIN_FOOD_PATCHES = 3  # fewer food patches in a crop = the container counts as empty for pairing
# Evaluation hook: when a list, every measured component appends (recipe, PairObs, doubtful), so
# stage 4 variants can be scored offline on the pipeline's own masks (training/eval_flic_e2e.py).
OBS_SINK: list[tuple[str, amount.PairObs, bool]] | None = None

_Grid = tuple[_Crop, tuple[NDArray[np.float32], NDArray[np.bool_], NDArray[np.bool_]]]


def _grid(img: Img, c: containers.Container, key: tuple[str, int], cache: dict[tuple[str, int], _Grid]) -> _Grid:
    if key not in cache:
        cr = _crop(img, c)
        cache[key] = (cr, _food_grid(cr))
    return cache[key]


def _look(g: _Grid) -> NDArray[np.float32] | None:
    feats, grid, _ = g[1]
    return feats[grid].mean(0) if int(grid.sum()) >= MIN_FOOD_PATCHES else None


def _pair_by_content(
    before: Img, after: Img, cb: list[containers.Container], det: list[containers.Container],
    reg: align.Registration, grids: dict[tuple[str, int], _Grid],
) -> tuple[list[containers.Container], dict[int, int], set[int], align.Registration]:
    """Pair before containers with after containers by the food they hold (see
    containers.match_by_content). The tray homography, when plausible, is only a tie-breaker, the
    position prior for the split, and the place where a loose item (fruit, bread) is looked for
    once it is gone."""
    diag = float(np.hypot(*after.shape[:2]))
    if reg.ok:
        pred = {i: containers.carry_over(c, reg.H, after.shape[:2]) for i, c in enumerate(cb)}
        if not containers.homography_agrees(cb, pred, det):
            # SIFT can lock onto a repeated pattern and return a confident but wrong homography
            reg = align.Registration(reg.H, reg.inliers, False)
    ca = det + containers.free_food(after, det)
    lb = [_look(_grid(before, c, ("b", i), grids)) for i, c in enumerate(cb)]
    la = [_look(_grid(after, c, ("a", j), grids)) for j, c in enumerate(ca)]
    H = reg.H if reg.ok else None
    pairs = containers.match_by_content(cb, lb, ca, la, diag, H)
    if reg.ok:
        # a loose item that is gone left nothing to pair with: measure where it lay (0 if eaten)
        for i, c in enumerate(cb):
            if c.kind == "free" and i not in pairs:
                p = containers.carry_over(c, reg.H, after.shape[:2])
                if p is not None:
                    pairs[i] = len(ca)
                    ca.append(p)
    shifted: set[int] = set()
    for i, j in pairs.items():
        if H is None:
            shifted.add(i)
            continue
        q = H @ np.array([*cb[i].center, 1.0])
        if np.hypot(*(q[:2] / q[2] - np.asarray(ca[j].center))) > 0.03 * diag:
            shifted.add(i)
    return ca, pairs, shifted, reg


def _pair_by_position(
    before: Img, after: Img, cb: list[containers.Container], det: list[containers.Container], reg: align.Registration,
) -> tuple[list[containers.Container], dict[int, int], set[int], align.Registration]:
    """Earlier method: tray homography predicts where each container went, detections in the after
    photo are matched to the predictions; without a homography, relative position only."""
    pairs: dict[int, int] = {}
    shifted: set[int] = set()  # before containers that moved on the tray (no position prior)
    pred: dict[int, containers.Container | None] = {}
    if reg.ok:
        pred = {i: containers.carry_over(c, reg.H, after.shape[:2]) for i, c in enumerate(cb)}
        if not containers.homography_agrees(cb, pred, det):
            # SIFT can lock onto a repeated pattern and return a confident but wrong homography
            # (seen on FLIC: 200+ inliers, 160 px shift, plates pushed out of the frame)
            reg = align.Registration(reg.H, reg.inliers, False)
    if reg.ok:
        # Plates move on the tray (patients push them around), so the tray homography only predicts
        # where each container should be. Containers are detected again in the after photo and
        # matched to the predicted ones; a predicted container nobody matched keeps its predicted
        # region (an emptied box or a fruit that is gone is still measured there).
        ca = []
        pred_ok = {i: p for i, p in pred.items() if p is not None}
        matched = containers.match_predicted(pred_ok, det, float(np.hypot(*after.shape[:2])))
        for i, p in pred_ok.items():
            j = matched.get(i)
            use = det[j] if j is not None and cb[i].kind != "free" else p
            if j is not None and np.hypot(*np.subtract(det[j].center, p.center)) > 0.03 * np.hypot(*after.shape[:2]):
                shifted.add(i)
            pairs[i] = len(ca)
            ca.append(use)
    else:
        ca = det + containers.free_food(after, det)
        pairs = dict(containers.match(cb, ca, float(np.hypot(*before.shape[:2]))))
        shifted = set(pairs)  # no trustworthy geometry: no position prior for the split either
    return ca, pairs, shifted, reg


def _jpeg(img: Img) -> bytes:
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
    return buf.tobytes() if ok else b""


def _apply_food_r1(
    before: Img, after: Img, comps: list[Component], results: dict[int, ComponentResult], warnings: list[str]
) -> None:
    """Replace the remaining share by the VLM's answer; keep the pipeline value where it gives none."""
    from app.vision import food_r1

    try:
        est = food_r1.estimate(_jpeg(before), _jpeg(after), [c.recipe for c in comps])
    except Exception as e:  # endpoint down or bad answer: the pipeline result stays
        warnings.append(f"Food-R1 nedostupný ({type(e).__name__}), použit odhad pipeline.")
        return
    for j, c in enumerate(comps):
        raw = est.get(c.recipe)
        if raw is None:
            continue
        # the same form layer as for the local estimator (no geometry: VLM answers are not areas)
        fin = amount.finalize(raw, _forma(c), "food_r1", None, c.recipe)
        r = fin.remaining
        results[j] = ComponentResult(
            c.recipe, c.form, results[j].container if j in results else None, r, None if r is None else 1 - r,
            fin.method,
            None if r is None else (1 - r) * c.energy_kj, None if r is None else (1 - r) * c.protein_g,
            results[j].area_before if j in results else 0.0, results[j].area_after if j in results else 0.0,
            confidence=fin.confidence, remaining_lo=fin.lo, remaining_hi=fin.hi, forma=_forma(c),
        )


# Clinical safety for containers missing in the AFTER photo:
# "unknown" (default for hospitals): never assume 100 % eaten when a bowl/fruit/yogurt may have been
# moved to the bedside table; return None + neurceno so the nurse confirms.
# "eaten": FLIC cafeteria heuristic (stacked/cleared plates counted as 0.0 left, low confidence).
CONTAINER_GONE_POLICY = os.environ.get("VISION_CONTAINER_GONE", "unknown").strip().lower()
_DEPTH_OK: bool | None = None


def _crop_depth(img: Img) -> NDArray[np.float32] | None:
    """Monocular depth map for a container crop via Depth Anything V2 Small (None if unavailable)."""
    global _DEPTH_OK
    if os.environ.get("VISION_DEPTH", "1").strip() == "0" or _DEPTH_OK is False:
        return None
    try:
        from app.vision import depth

        d = depth.estimate_depth(img)
        _DEPTH_OK = True
        return d
    except Exception:
        _DEPTH_OK = False
        return None


# Soup level: "color" = surface by its colour (amount.liquid_surface), "food" = the food-head mask
# (earlier; on synthetic FNUSA bowls it covered random patches and read ~100 % at half level).
SOUP_SURFACE = os.environ.get("VISION_SOUP_SURFACE", "color")


def _soup_surface_obs(obs: amount.PairObs, crb: _Crop, cra: _Crop, mb: NDArray[np.bool_], ma: NDArray[np.bool_]) -> amount.PairObs:
    model = amount.liquid_model(crb.img, mb)
    if model is None:
        return obs
    sb = amount.liquid_surface(crb.img, crb.mask, model)
    sa = amount.liquid_surface(cra.img, cra.mask, model)
    ab, aa = float(sb.sum()) / crb.norm, float(sa.sum()) / cra.norm
    if ab <= 0 or ab < obs.area_before:  # the colour blob must cover at least the food head's patches
        return obs
    if aa < 0.02 * ab:  # nothing of the surface colour left: empty bowl
        aa = 0.0
    return amount.PairObs(**{**obs.__dict__, "area_before": ab, "area_after": aa})


def _forma(c: Component) -> str:
    """forma: carried by the component (menu.MealComponent), else the kitchen context table
    (menu.components_for_recipes, by name + nearest kJ), else the name/form fallback rule."""
    own = getattr(c, "forma", None)
    if own:
        return amount.forma_of(c.recipe, c.form, own)
    return amount.forma_of(c.recipe, c.form, _table_forma(c.recipe, float(c.energy_kj or 0.0)))


_FORMA_CACHE: dict[tuple[str, float], str | None] = {}


def _table_forma(recipe: str, kj: float) -> str | None:
    key = (recipe, round(kj, 1))
    if key not in _FORMA_CACHE:
        try:
            from app.vision.menu import components_for_recipes

            hit = components_for_recipes([{"name": recipe, "energy_kj": kj} if kj else recipe])[0]
            _FORMA_CACHE[key] = hit.forma if hit is not None else None
        except Exception:  # no context table / older menu.py: the fallback rule decides
            _FORMA_CACHE[key] = None
    return _FORMA_CACHE[key]


def finalize_estimates(estimates: list[object], components: list[object] | None = None) -> list[object]:
    """The form layer for ANY estimator's output (Gemini, a local LLM, a nurse): each
    intake.LeftoverEstimate (or dict in its shape) goes through amount.finalize with the component's
    forma (from `components` = menu.MealComponent / Component matched by name, else the context table,
    else the name rule) and that source's calibrated interval. No geometry: packaged snaps to
    eaten / untouched / unknown, area->mass is not applied (a VLM answers in mass share)."""
    from app.vision.intake import LeftoverEstimate

    by_name: dict[str, object] = {}
    for c in components or []:
        by_name[str(getattr(c, "receptura", None) or getattr(c, "recipe", ""))] = c
    out: list[object] = []
    for e in estimates:
        est = e if isinstance(e, LeftoverEstimate) else LeftoverEstimate.from_dict(e)  # type: ignore[arg-type]
        comp = by_name.get(est.recipe)
        forma = getattr(comp, "forma", None) or _table_forma(est.recipe, float(getattr(comp, "kj", 0) or getattr(comp, "energy_kj", 0) or 0))
        forma = amount.forma_of(est.recipe, "", forma)
        fin = amount.finalize(est.fraction_left, forma, est.source or "*", None, est.recipe)
        if fin.remaining is None:
            out.append(LeftoverEstimate(est.recipe, None, None, None, "unknown", est.source, f"{fin.method}; {est.note}"))
            continue
        lo = est.lo if fin.lo is None else fin.lo  # calibrated interval wins over the estimator's own
        hi = est.hi if fin.hi is None else fin.hi
        conf = est.confidence if fin.lo is None else (
            "high" if fin.hi - fin.lo <= 0.10 else ("medium" if fin.hi - fin.lo <= amount.OK_WIDTH else "low"))
        if forma == "balene":
            conf = "low"  # rule thresholds unverified
        out.append(LeftoverEstimate(est.recipe, fin.remaining, lo, hi, conf, est.source, f"forma {forma}; {est.note}"))
    return out


def to_estimates(res: Analysis, source: str = "vision") -> list[object]:
    """The shared estimator schema (app.vision.intake.LeftoverEstimate) with the calibrated interval.
    confidence: unknown = not measured; else by interval width (<= 10 pp high, <= OK_WIDTH medium, low)."""
    from app.vision.intake import LeftoverEstimate

    out: list[object] = []
    for c in res.components:
        if c.remaining is None:
            out.append(LeftoverEstimate(c.recipe, None, None, None, "unknown", source, c.method))
            continue
        if c.remaining_lo is None or c.remaining_hi is None:
            conf = "low"
        else:
            w = c.remaining_hi - c.remaining_lo
            conf = "high" if w <= 0.10 else ("medium" if w <= amount.OK_WIDTH else "low")
        out.append(LeftoverEstimate(c.recipe, round(c.remaining, 3),
                                    None if c.remaining_lo is None else round(c.remaining_lo, 3),
                                    None if c.remaining_hi is None else round(c.remaining_hi, 3),
                                    conf, source, f"{c.method}; forma {c.forma}"))
    return out


def _measured(c: Component, kind: str, obs: amount.PairObs, doubtful: bool) -> ComponentResult:
    """Raw share from the local estimator, then the shared form layer (amount.finalize)."""
    forma = _forma(c)
    if forma == "tekute":
        raw, method = amount.soup_remaining(obs)
    elif forma == "balene":
        raw, method = None, "rule"
    elif forma == "celek":
        raw, method = (0.0, "empty") if obs.area_after <= 0 else (min(amount.area_ratio(obs), 1.0), "area_ratio")
    else:
        if obs.form not in ("sypke", "kase", "platek"):
            # the regressor saw only FLIC's pasta / veg / protein dish; pieces -> the protein dish
            obs = amount.PairObs(**{**obs.__dict__, "form": "platek" if forma == "kusy" else "kase"})
        raw, method = amount.remaining(obs)
    # `doubtful` (moved container, no homography) is NOT used for the confidence any more: on the FLIC
    # test the "ok" components had MAE 18.2 % vs 6.1 % for "nizka". The calibrated interval decides.
    src = amount.pipeline_source()
    est = amount.finalize(raw, forma, src, obs, c.recipe, raw_is_area=method == "area_ratio")
    method = method + est.method[len(src):] if est.method.startswith(src) else est.method
    r, conf = est.remaining, est.confidence
    return ComponentResult(
        c.recipe, c.form, kind, r, None if r is None else 1 - r, method,
        None if r is None else (1 - r) * c.energy_kj, None if r is None else (1 - r) * c.protein_g,
        obs.area_before, obs.area_after, confidence=conf, remaining_lo=est.lo, remaining_hi=est.hi, forma=forma,
    )


COLORS = np.array([(230, 25, 75), (60, 180, 75), (255, 225, 25), (0, 130, 200), (245, 130, 48), (145, 30, 180)], np.uint8)


def _overlay(cr: _Crop, pix: NDArray[np.int32]) -> Img:
    out = cr.img.copy()
    edge = cr.mask ^ cv2.erode(cr.mask.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    out[edge] = (255, 255, 255)
    for k in range(int(pix.max()) + 1):
        m = pix == k
        out[m] = (0.45 * out[m] + 0.55 * COLORS[k % len(COLORS)]).astype(np.uint8)
    return out


def analyze(before: Img, after: Img, comps: list[Component], debug: list[Img] | None = None) -> Analysis:
    """debug: if a list is given, before|after overlays per container are appended to it."""
    warnings: list[str] = []
    for name, im in (("před", before), ("po", after)):
        if blur_score(cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)) < 60:
            warnings.append(f"Fotka {name} je rozmazaná.")

    extra = _item_prompts(comps)
    cb = containers.find_containers(before, extra)
    cb += containers.free_food(before, cb)
    reg = align.register(before, after)
    det = containers.find_containers(after, extra)
    grids: dict[tuple[str, int], _Grid] = {}  # food grids of crops, reused by the measurement below
    if PAIRING == "content":
        ca, pairs, shifted, reg = _pair_by_content(before, after, cb, det, reg, grids)
    else:
        ca, pairs, shifted, reg = _pair_by_position(before, after, cb, det, reg)
    if not reg.ok:
        how = "obsahu" if PAIRING == "content" else "detekce"
        warnings.append(f"Fotky před a po se nepodařilo zarovnat, nádoby se párují jen podle {how} (méně přesné).")
    by_container = _assign_to_containers(before, cb, comps)

    results: dict[int, ComponentResult] = {}
    paired_boxes: list[dict[str, object]] = []
    for ib, comp_idx in by_container.items():
        crb, (fb, gb, pb) = _grid(before, cb[ib], ("b", ib), grids)
        sub = [comps[j] for j in comp_idx]
        lab_b, cents = components.assign_before(crb.img, fb, gb, [c.prompt for c in sub])
        pix_b = _pixel_labels(lab_b, pb)

        ia = pairs.get(ib)
        if ia is None:
            # Content pairing left this container without a partner while the rest of the tray paired.
            # On hospital wards patients often move a bowl, yogurt or fruit to the bedside table, so
            # by default (CONTAINER_GONE_POLICY="unknown") we NEVER assume 100 % eaten (which would
            # overestimate intake and hide malnutrition). Set VISION_CONTAINER_GONE=eaten for canteen
            # benchmarks where cleared plates are always empty.
            gone = PAIRING == "content" and bool(pairs)
            assume_eaten = gone and CONTAINER_GONE_POLICY == "eaten"
            if assume_eaten:
                warnings.append(f"Nádoba ({cb[ib].kind}) na fotce po chybí, bere se jako dojedená a odložená. Zkontrolujte.")
            elif gone:
                warnings.append(f"Nádoba ({cb[ib].kind}) na fotce po chybí — ověřte, zda pacient jídlo snědl nebo odložil stranou.")
            else:
                warnings.append(f"Nádobu ({cb[ib].kind}) se nepodařilo najít na fotce po jídle.")
            for k, j in enumerate(comp_idx):
                c = comps[j]
                ab = float((pix_b == k).sum()) / crb.norm
                if assume_eaten and ab > 0:
                    est = amount.finalize(0.0, _forma(c), amount.pipeline_source(), None, c.recipe)
                    results[j] = ComponentResult(c.recipe, c.form, cb[ib].kind, 0.0, 1.0, "container_gone",
                                                 c.energy_kj, c.protein_g, ab, 0.0, confidence="nizka",
                                                 remaining_lo=est.lo, remaining_hi=est.hi, forma=_forma(c))
                else:
                    method = "container_gone" if gone and ab > 0 else "container_missing"
                    results[j] = ComponentResult(c.recipe, c.form, cb[ib].kind, None, None, method, None,
                                                 None, ab, 0.0, confidence="neurceno", forma=_forma(c))
            continue
        paired_boxes.append({"items": [j + 1 for j in sorted(comp_idx)],
                             "before_box": cb[ib].box, "after_box": ca[ia].box, "area": cb[ib].area})
        cra, (fa, ga, pa) = _grid(after, ca[ia], ("a", ia), grids)
        prior = _carried_labels(lab_b, crb, cra, ga.shape, reg.H) if reg.ok and ib not in shifted else None
        lab_a = components.assign_after(fa, ga, cents, prior)
        pix_a = _pixel_labels(lab_a, pa)
        gray_b, gray_a = cv2.cvtColor(crb.img, cv2.COLOR_RGB2GRAY), cv2.cvtColor(cra.img, cv2.COLOR_RGB2GRAY)
        need_depth = any(_forma(comps[j]) == "hromada" for j in comp_idx)
        depth_b = _crop_depth(crb.img) if need_depth else None
        depth_a = _crop_depth(cra.img) if depth_b is not None else None
        if debug is not None:
            ob, oa = _overlay(crb, pix_b), _overlay(cra, pix_a)
            h = 360
            debug.append(np.hstack([cv2.resize(o, (round(o.shape[1] * h / o.shape[0]), h)) for o in (ob, oa)]))

        for k, j in enumerate(comp_idx):
            c = comps[j]
            mb, ma = pix_b == k, pix_a == k
            vb = va = hb = ha = 0.0
            if depth_b is not None and depth_a is not None and _forma(c) == "hromada":
                from app.vision import depth as _depth_mod

                vb, hb, _ = _depth_mod.food_volume_stats(depth_b, mb, crb.mask)
                va, ha, _ = _depth_mod.food_volume_stats(depth_a, ma, cra.mask)
            obs = amount.PairObs(
                form=c.form, container=cb[ib].kind,
                area_before=float(mb.sum()) / crb.norm, area_after=float(ma.sum()) / cra.norm,
                feat_before=fb[lab_b == k].mean(0) if (lab_b == k).any() else None,
                feat_after=fa[lab_a == k].mean(0) if (lab_a == k).any() else None,
                pieces_before=amount.n_pieces(mb), pieces_after=amount.n_pieces(ma),
                tex_before=amount.texture(gray_b, mb), tex_after=amount.texture(gray_a, ma),
                vol_before=vb, vol_after=va, height_before=hb, height_after=ha,
            )
            if obs.area_before > 0 and SOUP_SURFACE == "color" and _forma(c) == "tekute":
                obs = _soup_surface_obs(obs, crb, cra, mb, ma)
            if obs.area_before <= 0:
                results[j] = ComponentResult(c.recipe, c.form, cb[ib].kind, None, None, "not_found_before", None, None,
                                             confidence="neurceno")
                continue
            doubtful = (not reg.ok) or ib in shifted or obs.area_before < 0.02
            if OBS_SINK is not None:
                OBS_SINK.append((c.recipe, obs, doubtful))
            results[j] = _measured(c, cb[ib].kind, obs, doubtful)

    if ESTIMATOR == "food_r1":
        _apply_food_r1(before, after, comps, results, warnings)

    out: list[ComponentResult] = []
    for j, c in enumerate(comps):
        if j not in results:
            warnings.append(f"Složka „{c.recipe}“ nebyla na fotce nalezena.")
            results[j] = ComponentResult(c.recipe, c.form, None, None, None, "not_found", None, None, confidence="neurceno")
        out.append(results[j])
    ends = eaten_range(out, comps)
    return Analysis(
        components=out,
        energy_kj_eaten=sum(r.energy_kj_eaten or 0.0 for r in out),
        protein_g_eaten=sum(r.protein_g_eaten or 0.0 for r in out),
        energy_kj_served=sum(c.energy_kj for c in comps),
        protein_g_served=sum(c.protein_g for c in comps),
        warnings=warnings,
        energy_kj_eaten_lo=ends[0], energy_kj_eaten_hi=ends[1], protein_g_eaten_lo=ends[2], protein_g_eaten_hi=ends[3],
        paired_boxes=paired_boxes,
    )


def eaten_range(res: list[ComponentResult], comps: list[Component]) -> tuple[float, float, float, float]:
    """(kJ lo, kJ hi, protein lo, protein hi) eaten: lo takes every remaining share at its upper end."""
    e_lo = e_hi = p_lo = p_hi = 0.0
    for r, c in zip(res, comps):
        if r.remaining is None:
            continue
        hi = r.remaining if r.remaining_hi is None else r.remaining_hi
        lo = r.remaining if r.remaining_lo is None else r.remaining_lo
        e_lo += (1 - hi) * c.energy_kj
        e_hi += (1 - lo) * c.energy_kj
        p_lo += (1 - hi) * c.protein_g
        p_hi += (1 - lo) * c.protein_g
    return e_lo, e_hi, p_lo, p_hi
