"""Stage 3: split the food inside a container into the known components and carry the labels
over to the after photo.

Before photo: k-means on DINOv2 patch features (+ weak position) into k = number of menu
components expected in that container, then SigLIP scores each cluster crop against the
components' English prompts and the Hungarian algorithm gives one component per cluster.
After photo: every food patch goes to the component whose before-centroid is nearest in
feature space (food keeps its look while being eaten). The nurse can override in the app.
"""

from __future__ import annotations

import os

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from scipy.optimize import linear_sum_assignment
from sklearn.cluster import KMeans

from app.vision import models

Grid = NDArray[np.bool_]


def kmeans_regions(feats: NDArray[np.float32], food: Grid, k: int, seed: int = 0) -> NDArray[np.int32]:
    """Label grid (-1 = not food) with k clusters over food patches."""
    lab = np.full(food.shape, -1, np.int32)
    ys, xs = np.nonzero(food)
    if k <= 1 or len(ys) < k * 3:
        lab[food] = 0
        return lab
    f = feats[ys, xs]
    f = f / (np.linalg.norm(f, axis=1, keepdims=True) + 1e-6)
    pos = np.stack([ys / food.shape[0], xs / food.shape[1]], 1) * 0.5  # weak spatial prior
    km = KMeans(n_clusters=k, n_init=4, random_state=seed).fit(np.hstack([f, pos]))
    lab[ys, xs] = km.labels_
    return lab


def siglip_scores(crops: list[NDArray[np.uint8]], prompts: list[str]) -> NDArray[np.float32]:
    """(n_crops, n_prompts) image-text logits."""
    import torch

    proc, model = models.siglip()
    texts = [f"a photo of {p} on a hospital tray" for p in prompts]
    inp = proc(text=texts, images=[Image.fromarray(c) for c in crops], padding="max_length", return_tensors="pt")
    with torch.no_grad():
        out = model(**inp)
    return out.logits_per_image.numpy().astype(np.float32)


def crop_of(img: NDArray[np.uint8], grid_mask: Grid) -> NDArray[np.uint8]:
    """Image crop around a patch-grid region, everything outside the region greyed out."""
    import cv2

    m = cv2.resize(grid_mask.astype(np.uint8), (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST).astype(bool)
    ys, xs = np.nonzero(m)
    if len(ys) == 0:
        return img
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    out = img[y0:y1, x0:x1].copy()
    out[~m[y0:y1, x0:x1]] = 128
    return out


def assign_before(
    img: NDArray[np.uint8], feats: NDArray[np.float32], food: Grid, prompts: list[str]
) -> tuple[NDArray[np.int32], NDArray[np.float32]]:
    """Grid of component indices (-1 = none) and per-component mean features (k, D)."""
    k = len(prompts)
    lab = kmeans_regions(feats, food, k)
    if k > 1:
        crops = [crop_of(img, lab == c) for c in range(k)]
        s = siglip_scores(crops, prompts)  # cluster x prompt
        rows, cols = linear_sum_assignment(-s)
        remap = np.full(k, -1, np.int32)
        remap[rows] = cols
        lab = np.where(lab >= 0, remap[np.maximum(lab, 0)], -1)
    cents = np.stack([feats[lab == c].mean(0) if (lab == c).any() else np.zeros(feats.shape[-1], np.float32) for c in range(k)])
    return lab, cents


POSITION_BONUS = 0.15  # cosine-similarity units: food mostly stays where it was served
# Patches whose raw cosine similarity to every BEFORE food centroid falls below this are rejected as
# foreign objects / debris (napkin, cutlery, bone, peel) instead of being forced onto a dish.
MIN_AFTER_SIM = float(os.environ.get("VISION_MIN_AFTER_SIM", "0.25"))


def assign_after(
    feats: NDArray[np.float32],
    food: Grid,
    centroids: NDArray[np.float32],
    prior: NDArray[np.int32] | None = None,
    min_sim: float | None = None,
) -> NDArray[np.int32]:
    """Nearest before-centroid per food patch; prior = before labels carried into this grid by
    the tray homography (-1 = unknown) adds a bonus for staying in place. Patches dissimilar to
    every BEFORE centroid (< min_sim) stay -1 (rejected as non-food debris)."""
    lab = np.full(food.shape, -1, np.int32)
    ys, xs = np.nonzero(food)
    if len(ys) == 0:
        return lab
    f = feats[ys, xs].astype(np.float32)
    f = f / (np.linalg.norm(f, axis=1, keepdims=True) + 1e-6)
    cnorm = np.linalg.norm(centroids, axis=1, keepdims=True)
    c = centroids / (cnorm + 1e-6)
    raw = f @ c.T
    s = raw.copy()
    if prior is not None:
        p = prior[ys, xs]
        has = p >= 0
        s[np.nonzero(has)[0], p[has]] += POSITION_BONUS
    best = np.argmax(s, axis=1)
    thr = MIN_AFTER_SIM if min_sim is None else min_sim
    if thr > 0 and float(cnorm.max()) > 1e-6:
        keep = raw[np.arange(len(best)), best] >= thr
        lab[ys[keep], xs[keep]] = best[keep]
    else:
        lab[ys, xs] = best
    return lab
