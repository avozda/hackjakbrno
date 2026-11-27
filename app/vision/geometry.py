"""Container geometry: rim ellipse -> canonical circle, so before/after areas are comparable.

A plate or bowl is the same physical object in both photos. Mapping its rim ellipse to a
circle of fixed radius removes perspective tilt and distance per container, without knowing
the tray layout or the real size.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

Mask = NDArray[np.bool_]
CANON_R = 256  # radius of the canonical circle in px; canonical image is (2R x 2R)


@dataclass(frozen=True)
class Ellipse:
    cx: float
    cy: float
    a: float  # semi-axis along angle
    b: float  # other semi-axis
    angle_deg: float

    @property
    def ratio(self) -> float:
        return min(self.a, self.b) / max(self.a, self.b)


def fit_ellipse(mask: Mask) -> Ellipse | None:
    """Ellipse of the outer contour of a (container) mask. None for tiny/degenerate masks."""
    m = mask.astype(np.uint8)
    contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    c = max(contours, key=cv2.contourArea)
    if len(c) < 20 or cv2.contourArea(c) < 400:
        return None
    hull = cv2.convexHull(c)  # food overhanging the rim must not dent the ellipse
    if len(hull) < 5:
        return None
    (cx, cy), (w, h), ang = cv2.fitEllipse(hull)
    return Ellipse(cx, cy, w / 2, h / 2, ang)


def ellipse_to_circle(e: Ellipse, r: int = CANON_R) -> NDArray[np.float64]:
    """Affine 2x3 matrix mapping the ellipse onto a centred circle of radius r.

    An affine map is exact for a circle seen under weak perspective (phone ~40-60 cm away,
    plate ~25 cm), which is the regime of tray photos.
    """
    t = np.deg2rad(e.angle_deg)
    rot = np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]])  # image -> ellipse axes
    scale = np.diag([r / e.a, r / e.b])
    lin = scale @ rot
    lin = rot.T @ lin  # keep the original orientation (only stretch along the axes)
    off = np.array([r, r]) - lin @ np.array([e.cx, e.cy])
    return np.hstack([lin, off[:, None]])


def warp(img: NDArray[np.generic], m: NDArray[np.float64], r: int = CANON_R, nearest: bool = False) -> NDArray[np.generic]:
    flags = cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR
    return cv2.warpAffine(img, m, (2 * r, 2 * r), flags=flags, borderMode=cv2.BORDER_CONSTANT)


def warp_mask(mask: Mask, m: NDArray[np.float64], r: int = CANON_R) -> Mask:
    return warp(mask.astype(np.uint8), m, r, nearest=True).astype(bool)


def area_in_canon(mask: Mask, e: Ellipse) -> float:
    """Mask area as a fraction of the container's rim disc (scale and tilt free)."""
    return float(mask.sum()) / (np.pi * e.a * e.b)


def blur_score(gray: NDArray[np.uint8]) -> float:
    """Variance of Laplacian; < ~60 on a 1024 px photo means visibly blurred."""
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())
