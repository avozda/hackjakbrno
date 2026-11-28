"""Stage 2: food vs. not-food per pixel, from frozen DINOv2-small patch features + a trained
linear head (training/train_food_head.py). CPU friendly: one backbone pass per image crop.

Classes: 0 = not food (plate, tray, table, napkin, cutlery), 1 = food.
Sauce smears count as not food: they carry negligible mass (FLIC masks leave them out).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

from app.vision import models

PATCH = 14
HEAD_PATH = models.REPO_ROOT / "models" / "food_head.npz"


def patch_features(img: NDArray[np.uint8], side: int = 448) -> NDArray[np.float32]:
    """(H/14, W/14, 384) DINOv2-small patch tokens for an RGB image resized to ~side px.

    Keeps the aspect ratio; both sides become multiples of 14.
    """
    import torch

    _, model = models.dinov2()
    h, w = img.shape[:2]
    s = side / max(h, w)
    gh, gw = max(1, round(h * s / PATCH)), max(1, round(w * s / PATCH))
    x = cv2.resize(img, (gw * PATCH, gh * PATCH), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    t = torch.from_numpy(x.transpose(2, 0, 1))[None]
    with torch.no_grad():
        tok = model(pixel_values=t).last_hidden_state[0, 1:]  # drop CLS
    n_reg = tok.shape[0] - gh * gw  # register tokens, if the checkpoint has any
    return tok[n_reg:].reshape(gh, gw, -1).numpy().astype(np.float32)


def _head() -> tuple[NDArray[np.float32], NDArray[np.float32], NDArray[np.float32], NDArray[np.float32]]:
    return _load_head(HEAD_PATH)  # module global, so evaluation can point it at another head


@lru_cache(maxsize=4)
def _load_head(path: Path) -> tuple[NDArray[np.float32], NDArray[np.float32], NDArray[np.float32], NDArray[np.float32]]:
    z = np.load(path)
    return z["mean"], z["std"], z["w"], z["b"]


def food_prob_from_features(f: NDArray[np.float32], shape: tuple[int, int]) -> NDArray[np.float32]:
    """Food probability at image resolution `shape` (h, w), bilinear from the patch grid."""
    mean, std, w, b = _head()
    logits = ((f.astype(np.float32) - mean) / std) @ w + b  # (gh, gw)
    p = 1.0 / (1.0 + np.exp(-logits))
    return cv2.resize(p.astype(np.float32), (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)


def food_prob(img: NDArray[np.uint8], side: int = 448) -> NDArray[np.float32]:
    """Food probability at full image resolution."""
    return food_prob_from_features(patch_features(img, side), img.shape[:2])


def _sample_points(mask: NDArray[np.bool_], score: NDArray[np.float32], k: int, highest: bool = True) -> list[list[float]]:
    """Pick up to k well-separated (x, y) prompt points from `mask` ordered by `score`."""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return []
    vals = score[ys, xs]
    order = np.argsort(-vals if highest else vals)
    min_dist2 = (0.12 * max(mask.shape)) ** 2
    pts: list[list[float]] = []
    for idx in order:
        x, y = float(xs[idx]), float(ys[idx])
        if all((x - px) ** 2 + (y - py) ** 2 >= min_dist2 for px, py in pts):
            pts.append([x, y])
            if len(pts) >= k:
                break
    return pts


def refine_food_mask(
    img: NDArray[np.uint8],
    prob: NDArray[np.float32],
    container_mask: NDArray[np.bool_],
    threshold: float = 0.5,
) -> NDArray[np.bool_]:
    """Refine the coarse 14px-stride food-head mask using SAM 2 point prompts inside `container_mask`.

    Samples high-confidence food peaks as positive points and clean container surface as negative points.
    Falls back to `(prob > threshold) & container_mask` if weights are unavailable or if SAM 2 leaks onto
    the whole plate (IoU guard).
    """
    base = (prob > threshold) & container_mask
    if int(base.sum()) < 40:
        return base
    pos = _sample_points((prob >= 0.75) & container_mask, prob, k=4, highest=True)
    if not pos:
        pos = _sample_points(base, prob, k=2, highest=True)
    neg = _sample_points((prob <= 0.15) & container_mask, prob, k=4, highest=False)
    if not pos or not neg:
        return base
    try:
        import torch
        from PIL import Image

        proc, model = models.sam2()
        points = [[pos + neg]]
        labels = [[[1] * len(pos) + [0] * len(neg)]]
        inp = proc(images=Image.fromarray(img), input_points=points, input_labels=labels, return_tensors="pt")
        with torch.no_grad():
            out = model(**inp, multimask_output=False)
        refined = proc.post_process_masks(out.pred_masks.cpu(), inp["original_sizes"], max_sprinkle_area=80)[0][0, 0]
        cand = refined.numpy().astype(bool) & container_mask
    except Exception:
        return base
    inter = int((cand & base).sum())
    union = int((cand | base).sum())
    iou = inter / union if union else 0.0
    cover = float(cand.sum()) / max(1, int(container_mask.sum()))
    if iou < 0.45 or cover > 0.96:
        return base
    return cand
