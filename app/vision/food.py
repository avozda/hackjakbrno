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
