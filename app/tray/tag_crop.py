from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


@dataclass
class TagCrop:
    image: Image.Image
    corners: np.ndarray
    score: float
    flipped: bool
    long_side_px: float = 0.0


# Largest share of the frame the tag may cover. Overhead tray photos have the tag at ~1-5%, but
# phone close-ups of the tag fill most of the frame; 0.06 rejected every close-up. Raising it
# leaves the chosen crop unchanged on all 14 FNUSA overhead photos (plates fail fill/aspect).
MAX_TAG_AREA = 0.9


def _candidates(rgb: np.ndarray):
    h, w = rgb.shape[:2]
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    v_thr = max(150, int(np.percentile(hsv[..., 2], 90)) - 40)
    mask = ((hsv[..., 1] < 45) & (hsv[..., 2] > v_thr)).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    img_area = h * w
    for c in contours:
        area = cv2.contourArea(c)
        if not (0.002 * img_area < area < MAX_TAG_AREA * img_area):
            continue
        rect = cv2.minAreaRect(c)
        (rw, rh) = rect[1]
        if min(rw, rh) < 20:
            continue
        aspect = max(rw, rh) / min(rw, rh)
        fill = area / (rw * rh)
        if not (1.1 < aspect < 2.6) or fill < 0.80:
            continue
        hull = cv2.convexHull(c)
        solidity = area / max(cv2.contourArea(hull), 1)
        score = fill * solidity - 0.15 * abs(aspect - 1.45)
        yield score, rect


def _order(pts: np.ndarray) -> np.ndarray:
    pts = pts.astype(np.float32)
    if np.linalg.norm(pts[0] - pts[1]) < np.linalg.norm(pts[1] - pts[2]):
        pts = np.roll(pts, -1, axis=0)
    return pts


def _ink_layout_score(gray: np.ndarray) -> float:
    h, w = gray.shape
    m = 0.06
    g = gray[int(h * m): int(h * (1 - m)), int(w * m): int(w * (1 - m))]
    ink = (g < np.percentile(g, 50) - 40).astype(np.float32)
    if ink.sum() < 10:
        return 0.0
    gh, gw = ink.shape
    top = ink[: gh * 2 // 5].mean()
    bottom_right = ink[gh // 2:, gw // 2:].mean()
    bottom_left = ink[gh // 2:, : gw // 2].mean()
    return top + bottom_left - 2 * bottom_right


def _expand(corners: np.ndarray, margin: float) -> np.ndarray:
    c = corners.mean(axis=0)
    return c + (corners - c) * (1 + margin)


def find_tag(image: Image.Image, out_long_side: int = 900, margin: float = 0.08) -> TagCrop | None:
    rgb = np.asarray(image.convert("RGB"))
    scale = 1600 / max(rgb.shape[:2])
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    s = scale if scale < 1 else 1.0
    cands = sorted(_candidates(small), key=lambda t: t[0], reverse=True)
    if not cands:
        return None
    score, rect = cands[0]
    corners = _expand(cv2.boxPoints(rect) / s, margin)
    pts = _order(corners)
    long = np.linalg.norm(pts[0] - pts[1])
    short = np.linalg.norm(pts[1] - pts[2])
    k = out_long_side / long
    W, H = int(long * k), int(short * k)
    dst = np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]], np.float32)
    M = cv2.getPerspectiveTransform(pts, dst)
    warped = cv2.warpPerspective(rgb, M, (W, H), flags=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(warped, cv2.COLOR_RGB2GRAY)
    flipped = _ink_layout_score(cv2.rotate(gray, cv2.ROTATE_180)) > _ink_layout_score(gray)
    if flipped:
        warped = cv2.rotate(warped, cv2.ROTATE_180)
    return TagCrop(image=Image.fromarray(warped), corners=corners, score=float(score), flipped=flipped,
                   long_side_px=float(long))
