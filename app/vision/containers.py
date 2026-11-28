"""Stage 1: find containers (plate, bowl, box, cup) with Grounding DINO, cut them out with SAM 2,
fit the rim ellipse, and match containers between the before and after photo.

Universal: no tray template. The only assumption is that containers are roughly round or
rectangular and stay on the tray between the two photos.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image
from scipy.optimize import linear_sum_assignment

from app.vision import models
from app.vision.geometry import Ellipse, Mask, fit_ellipse

Img = NDArray[np.uint8]  # RGB, HxWx3
KINDS = ("plate", "bowl", "box", "cup")
PROMPT = "a plate. a bowl. a plastic box. a cup."


@dataclass
class Container:
    kind: str
    box: tuple[float, float, float, float]
    score: float
    mask: Mask
    ellipse: Ellipse | None
    extra: dict[str, float] = field(default_factory=dict)

    @property
    def center(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self.box
        return (x0 + x1) / 2, (y0 + y1) / 2

    @property
    def area(self) -> float:
        return float(self.mask.sum())


def _kind(label: str) -> str:
    for k in KINDS:
        if k in label:
            return k
    return "box"


def _iou(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def _inside(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """Share of box a that lies inside box b."""
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    area = (a[2] - a[0]) * (a[3] - a[1])
    return inter / area if area > 0 else 0.0


def prompt_for(extra: list[str] | None) -> str:
    """Container prompt + the tray's own small items from the menu (open-vocabulary detection:
    'butter portion', 'fresh fruit' ... are found as objects even outside any container)."""
    items = [e.strip().lower().rstrip(".") for e in (extra or []) if e.strip()]
    items = [e for e in dict.fromkeys(items) if e not in PROMPT]
    return PROMPT + ("" if not items else " " + " ".join(f"{e}." for e in items))


def detect_boxes(
    img: Img, threshold: float = 0.3, text: str = PROMPT
) -> list[tuple[str, tuple[float, float, float, float], float]]:
    cands = _detect_raw(img, threshold, text)
    return [cands[i] for i in keep_detections(cands, img.shape[1], img.shape[0])]


def _detect_raw(
    img: Img, threshold: float = 0.3, text: str = PROMPT
) -> list[tuple[str, tuple[float, float, float, float], float]]:
    """All Grounding DINO boxes above the threshold, before keep_detections."""
    import torch

    proc, model = models.grounding_dino()
    pil = Image.fromarray(img)
    inp = proc(images=pil, text=text, return_tensors="pt")
    with torch.no_grad():
        out = model(**inp)
    res = proc.post_process_grounded_object_detection(
        out, inp.input_ids, threshold=threshold, text_threshold=0.25, target_sizes=[pil.size[::-1]]
    )[0]
    labels = res.get("text_labels", res.get("labels"))
    h, w = img.shape[:2]
    cands = []
    for lab, box, sc in zip(labels, res["boxes"].tolist(), res["scores"].tolist()):
        b = (max(0.0, box[0]), max(0.0, box[1]), min(float(w), box[2]), min(float(h), box[3]))
        cands.append((_kind(str(lab)), b, float(sc)))
    return cands


Det = tuple[str, tuple[float, float, float, float], float]


def _box_area(b: tuple[float, ...]) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def filter_detections(cands: list[Det], w: int, h: int) -> list[Det]:
    return [cands[i] for i in keep_detections(cands, w, h)]


def keep_detections(cands: list[Det], w: int, h: int) -> list[int]:
    """Raw detections -> containers, highest score first.

    - The tray is not a container. It comes either as a box over most of the photo (> 60 %) or,
      on a tray with compartments, as "a plastic box" around half of the photo that encloses the
      plate (FNUSA: it swallowed the fruit, butter and ham lying in the compartments). A detection
      enclosing a plate, or a large one (> 30 % of the photo) enclosing another detection, is the tray.
    - Duplicates (same object, other label) and parts of a kept container are merged into it.
    """
    order = sorted(range(len(cands)), key=lambda i: -cands[i][2])
    tray = set()
    for i in order:
        a = cands[i][1]
        if _box_area(a) > 0.6 * w * h:
            tray.add(i)
            continue
        inner = [
            cands[j][0] for j in order
            if j != i and _inside(cands[j][1], a) > 0.85 and _box_area(cands[j][1]) < 0.7 * _box_area(a)
            and _box_area(cands[j][1]) <= 0.6 * w * h
        ]
        if "plate" in inner or (inner and _box_area(a) > 0.3 * w * h):
            tray.add(i)
    kept: list[int] = []
    for i in order:
        if i in tray:
            continue
        b = cands[i][1]
        if any(_iou(b, cands[k][1]) > 0.5 or _inside(b, cands[k][1]) > 0.85 for k in kept):
            continue  # duplicate (same object, other label) or a part of a kept container
        kept.append(i)
    return kept


def sam_boxes(img: Img, boxes: list[tuple[float, float, float, float]]) -> list[Mask]:
    if not boxes:
        return []
    import torch

    proc, model = models.sam2()
    inp = proc(images=Image.fromarray(img), input_boxes=[[list(b) for b in boxes]], return_tensors="pt")
    with torch.no_grad():
        o = model(**inp, multimask_output=False)
    masks = proc.post_process_masks(o.pred_masks.cpu(), inp["original_sizes"], max_sprinkle_area=150)[0][:, 0]
    return [m.numpy().astype(bool) for m in masks]


def _detect_and_cut(img: Img, text: str = PROMPT) -> tuple[list[tuple[str, tuple[float, float, float, float], float]], list[Mask]]:
    """Grounding DINO + SAM 2, optionally cached on disk (env VISION_CACHE_DIR, development only:
    lets evaluation iterations skip the ~7 s per photo; never set it on the hospital server)."""
    import hashlib
    import os
    from pathlib import Path

    cache = os.environ.get("VISION_CACHE_DIR")
    path = None
    h, w = img.shape[:2]
    if cache:
        # "raw2": all detector boxes, filtered below on every read (older entries hold boxes that
        # an earlier filter already dropped; they are re-filtered too, but cannot get those back)
        key = hashlib.sha1(img.tobytes() + text.encode() + b"raw2").hexdigest()[:20] + f"_{h}x{w}"
        path = Path(cache) / f"{key}.npz"
        if path.exists():
            z = np.load(path, allow_pickle=False)
            dets = [(str(k), tuple(float(v) for v in b), float(s)) for k, b, s in zip(z["kinds"], z["boxes"], z["scores"])]
            masks = [np.unpackbits(m, count=h * w).reshape(h, w).astype(bool) for m in z["masks"]] if len(dets) else []
            keep = keep_detections(dets, w, h)  # type: ignore[arg-type]
            return [dets[i] for i in keep], [masks[i] for i in keep]  # type: ignore[misc]
    dets = _detect_raw(img, text=text)
    masks = sam_boxes(img, [d[1] for d in dets])
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            path, kinds=np.array([d[0] for d in dets], dtype="U8"), boxes=np.array([d[1] for d in dets], np.float64).reshape(-1, 4),
            scores=np.array([d[2] for d in dets]), masks=np.array([np.packbits(m) for m in masks]) if masks else np.zeros((0, 1), np.uint8),
        )
    keep = keep_detections(dets, w, h)
    return [dets[i] for i in keep], [masks[i] for i in keep]


def find_containers(img: Img, extra: list[str] | None = None) -> list[Container]:
    """Containers + (with `extra`) the tray's own small items named in the menu."""
    dets, masks = _detect_and_cut(img, prompt_for(extra))
    out: list[Container] = []
    for (kind, box, score), m in zip(dets, masks):
        # SAM often returns only the visible container surface (the rim around the food):
        # the container region is its filled convex hull, and fitting the rim ellipse to the
        # filled hull avoids distortion from partial/broken rims.
        hull = filled_hull(m)
        out.append(Container(kind, box, score, hull, fit_ellipse(hull) if kind in ("plate", "bowl", "cup") else None))
    return out


def free_food(img: Img, known: list[Container], min_frac: float = 0.002) -> list[Container]:
    """Food lying outside every detected container (fruit or bread in a tray compartment):
    each food blob from the food head becomes a container of kind "free"."""
    from app.vision.food import food_prob

    h, w = img.shape[:2]
    food = food_prob(img) > 0.5
    taken = np.zeros((h, w), np.uint8)
    for c in known:
        taken |= c.mask.astype(np.uint8)
    k = max(3, int(0.02 * np.hypot(h, w)))
    taken = cv2.dilate(taken, np.ones((k, k), np.uint8)).astype(bool)
    rest = (food & ~taken).astype(np.uint8)
    rest = cv2.morphologyEx(rest, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(rest, connectivity=8)
    out: list[Container] = []
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] < min_frac * h * w:
            continue
        x, y, bw, bh = stats[i, :4]
        blob = cv2.dilate((lab == i).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
        out.append(Container("free", (float(x), float(y), float(x + bw), float(y + bh)), 0.0, filled_hull(blob), None))
    return out


def carry_over(c: Container, H: NDArray[np.float64], shape: tuple[int, int]) -> Container | None:
    """Container moved into the after photo by the tray homography; None if it left the frame."""
    from app.vision.align import warp_mask

    m = warp_mask(c.mask, H, shape)
    if m.sum() < 0.5 * c.mask.sum():
        return None
    ys, xs = np.nonzero(m)
    box = (float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1))
    return Container(c.kind, box, c.score, m, fit_ellipse(m) if c.ellipse is not None else None)


def filled_hull(mask: Mask) -> Mask:
    m = mask.astype(np.uint8)
    contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return mask
    big = max(contours, key=cv2.contourArea)
    out = np.zeros_like(m)
    cv2.fillPoly(out, [cv2.convexHull(big)], 1)
    return out.astype(bool)


def homography_agrees(
    before: list[Container], pred: dict[int, Container | None], det: list[Container], min_iou: float = 0.3
) -> bool:
    """Is the tray homography plausible? Most real containers carried into the after photo must
    land on a container detected there (box IoU >= min_iou). Plates a patient moved fail this
    individually, so it is a majority vote, not all-or-nothing."""
    real = [i for i, c in enumerate(before) if c.kind != "free"]
    if not real or not det:
        return True  # nothing to check against: keep the homography
    hits = 0
    for i in real:
        p = pred.get(i)
        if p is not None and max(_iou(p.box, d.box) for d in det) >= min_iou:
            hits += 1
    return hits >= max(1, (len(real) + 1) // 2)


def match_predicted(pred: dict[int, Container], det: list[Container], img_diag: float) -> dict[int, int]:
    """Predicted (homography-carried) containers -> detected containers in the after photo.
    Hungarian on centre distance, size and kind; a plate may have moved up to ~1/3 of the photo."""
    keys = [k for k, p in pred.items() if p.kind != "free"]
    if not keys or not det:
        return {}
    cost = np.zeros((len(keys), len(det)))
    for a, k in enumerate(keys):
        p = pred[k]
        for b, d in enumerate(det):
            dist = np.hypot(*np.subtract(p.center, d.center)) / img_diag
            size = abs(np.log((d.area + 1) / (p.area + 1)))
            cost[a, b] = 3 * dist + 0.7 * size + (0 if d.kind == p.kind else 0.5)
    rows, cols = linear_sum_assignment(cost)
    return {keys[r]: int(c) for r, c in zip(rows, cols) if cost[r, c] < 1.2}


@dataclass
class PairingWeights:
    """Costs for pairing containers across the two photos (calibrated on the FLIC dev split)."""

    app: float = 1.0  # x (1 - cosine) of the mean food features inside the two containers
    app_empty: float = 0.35  # appearance cost when the after container holds no food
    # x distance (/ image diagonal) between the homography-carried and the detected centre. Off: on
    # the 62 FLIC dev trays the homography follows the tray while the plates move on it; pairs with
    # leftovers matched right 60/62 without it, 50/62 at 1.0, 35/62 at 2.0
    pos: float = 0.0
    size: float = 0.5  # x |log area ratio|
    kind: float = 0.3  # detector label differs
    unmatched: float = 0.8  # cost of leaving a before container without a partner (gone from the tray)


ROUND = frozenset({"bowl", "cup"})  # the detector names one round bowl or compartment either way


def _same_family(a: str, b: str) -> bool:
    return a == b or "free" in (a, b) or (a in ROUND and b in ROUND)


def match_by_content(
    before: list[Container],
    look_before: list[NDArray[np.float32] | None],
    after: list[Container],
    look_after: list[NDArray[np.float32] | None],
    img_diag: float,
    H: NDArray[np.float64] | None = None,
    w: PairingWeights | None = None,
) -> dict[int, int]:
    """Before container -> after container, by what they hold.

    Patients push plates around, stack the empty ones and turn the tray (FLIC: 180 degrees), so
    position alone pairs wrongly. Leftovers keep the look of the served food, so the main cost is
    the distance of the mean DINOv2 food features (look_* = None: no food inside). An empty after
    container fits any eaten-up before container equally. Position through the tray homography
    (H, when the registration holds) only breaks ties. A before container whose cheapest partner
    costs more than `unmatched` stays unpaired (removed or stacked under another plate).
    """
    w = w or PairingWeights()
    if not before or not after:
        return {}

    def unit(f: NDArray[np.float32]) -> NDArray[np.float32]:
        return f / (np.linalg.norm(f) + 1e-6)

    nb, na = len(before), len(after)
    cost = np.zeros((nb, na))
    for i, b in enumerate(before):
        cb = np.asarray(b.center, np.float64)
        if H is not None:
            p = H @ np.array([cb[0], cb[1], 1.0])
            cb = p[:2] / p[2]
        for j, a in enumerate(after):
            fb, fa = look_before[i], look_after[j]
            if fa is None or fb is None:
                app = w.app_empty
            else:
                app = w.app * (1.0 - float(unit(fb) @ unit(fa)))
            pos = w.pos * float(np.hypot(*(cb - np.asarray(a.center)))) / img_diag if H is not None else 0.0
            size = w.size * abs(float(np.log((a.area + 1) / (b.area + 1))))
            kind = 0.0 if _same_family(a.kind, b.kind) else w.kind
            cost[i, j] = app + pos + size + kind
    # dummy columns: every before container may stay unpaired at cost `unmatched`
    full = np.hstack([cost, np.full((nb, nb), w.unmatched)])
    rows, cols = linear_sum_assignment(full)
    return {int(r): int(c) for r, c in zip(rows, cols) if c < na}


def match(before: list[Container], after: list[Container], img_diag: float) -> list[tuple[int, int]]:
    """Pair containers across photos (Hungarian on kind + relative position + size).

    Positions are taken relative to the centroid of all containers, so moving or rotating the
    tray slightly between the photos does not break the matching.
    """
    if not before or not after:
        return []

    def rel(cs: list[Container]) -> NDArray[np.float64]:
        p = np.array([c.center for c in cs])
        return (p - p.mean(0)) / img_diag

    pb, pa = rel(before), rel(after)
    cost = np.zeros((len(before), len(after)))
    for i, b in enumerate(before):
        for j, a in enumerate(after):
            size = abs(np.log((a.area + 1) / (b.area + 1)))
            cost[i, j] = np.linalg.norm(pb[i] - pa[j]) * 4 + 0.5 * size + (0 if a.kind == b.kind else 0.7)
    rows, cols = linear_sum_assignment(cost)
    return [(int(i), int(j)) for i, j in zip(rows, cols) if cost[i, j] < 1.5]
