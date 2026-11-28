"""Monocular 3D height & relative volume cues via Depth Anything V2 Small (Apache 2.0, CPU-friendly).

2D food area cannot distinguish a tall mound of risotto/mashed potatoes from a flat smeared layer.
Fitting a 2D plane to the empty container rim/surface in the relative depth map and integrating
positive height above that plane inside the food mask gives a scale-free 3D volume ratio
(vol_after / vol_before) and height ratio for before/after crops.
"""

from __future__ import annotations

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

from app.vision import models
from app.vision.geometry import Mask

Img = NDArray[np.uint8]


def estimate_depth(img: Img) -> NDArray[np.float32]:
    """Relative depth map (H, W) normalized to [0, 1]; higher values = closer to camera (taller food)."""
    import torch

    proc, model = models.depth()
    pil = Image.fromarray(img)
    inp = proc(images=pil, return_tensors="pt")
    with torch.no_grad():
        out = model(**inp)
    raw = out.predicted_depth[0].cpu().numpy().astype(np.float32)
    h, w = img.shape[:2]
    if raw.shape != (h, w):
        raw = cv2.resize(raw, (w, h), interpolation=cv2.INTER_LINEAR)
    lo, hi = float(np.percentile(raw, 2)), float(np.percentile(raw, 98))
    if hi - lo < 1e-6:
        return np.zeros((h, w), np.float32)
    return np.clip((raw - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)


def _reference_pixels(food_mask: Mask, container_mask: Mask) -> Mask:
    """Empty plate/container pixels around the food (used to fit the base container plane)."""
    dil = cv2.dilate(food_mask.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
    ref = container_mask & ~dil
    if int(ref.sum()) >= 30:
        return ref
    # Food fills almost the whole container: fall back to the container's outer rim ring.
    eroded = cv2.erode(container_mask.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    rim = container_mask & ~eroded
    return rim if int(rim.sum()) >= 15 else container_mask


def fit_base_plane(depth: NDArray[np.float32], ref_mask: Mask) -> NDArray[np.float32]:
    """Least-squares plane z = a*x + b*y + c over `ref_mask` (normalized coordinates)."""
    h, w = depth.shape
    ys, xs = np.nonzero(ref_mask)
    if len(xs) < 10:
        med = float(np.median(depth[ref_mask])) if len(xs) else float(np.median(depth))
        return np.full((h, w), med, np.float32)
    # Subsample deterministically for speed on large crops.
    step = max(1, len(xs) // 2000)
    xs_s = xs[::step].astype(np.float64) / max(1, w)
    ys_s = ys[::step].astype(np.float64) / max(1, h)
    zs_s = depth[ys[::step], xs[::step]].astype(np.float64)
    A = np.column_stack([xs_s, ys_s, np.ones_like(xs_s)])
    coef, *_ = np.linalg.lstsq(A, zs_s, rcond=None)
    gy, gx = np.mgrid[0:h, 0:w]
    plane = coef[0] * (gx / max(1, w)) + coef[1] * (gy / max(1, h)) + coef[2]
    return plane.astype(np.float32)


def food_volume_stats(depth: NDArray[np.float32], food_mask: Mask, container_mask: Mask) -> tuple[float, float, float]:
    """Return (normalized_volume, mean_height, p90_height) of `food_mask` above the container plane.

    normalized_volume = sum(max(0, depth - plane) over food_mask) / max(1, container_mask.sum()),
    so comparing BEFORE and AFTER crops of the same container is resolution-invariant.
    """
    if not food_mask.any():
        return 0.0, 0.0, 0.0
    ref = _reference_pixels(food_mask, container_mask)
    plane = fit_base_plane(depth, ref)
    height = np.maximum(0.0, depth - plane)
    vals = height[food_mask]
    denom = float(max(1, int(container_mask.sum())))
    vol = float(vals.sum()) / denom
    mean_h = float(vals.mean())
    p90_h = float(np.percentile(vals, 90))
    return vol, mean_h, p90_h
