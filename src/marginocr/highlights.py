"""Detección de resaltadores por rangos HSV. Código original, no copiado."""

from __future__ import annotations

import cv2
import numpy as np

from .contract import BBox, Region
from .geometry import near_border
from .preprocess import to_gray

# Rangos HSV de OpenCV (H: 0-179). S y V altos evitan papel crema y tinta.
COLOR_RANGES: dict[str, list[tuple[tuple[int, int, int], tuple[int, int, int]]]] = {
    "yellow": [((20, 70, 90), (38, 255, 255))],
    "orange": [((8, 80, 90), (20, 255, 255))],
    "green": [((40, 50, 70), (85, 255, 255))],
    "pink": [
        ((140, 50, 90), (175, 255, 255)),
        ((0, 60, 90), (8, 255, 255)),
    ],
}

MIN_AREA_RATIO = 0.0004
MAX_AREA_RATIO = 0.35


def _mask_for_color(hsv: np.ndarray, ranges: list[tuple]) -> np.ndarray:
    mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
    for lower, upper in ranges:
        mask = cv2.bitwise_or(mask, cv2.inRange(hsv, np.array(lower), np.array(upper)))
    return mask


def _clean_mask(mask: np.ndarray) -> np.ndarray:
    open_k = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    close_k = cv2.getStructuringElement(cv2.MORPH_RECT, (17, 5))
    cleaned = cv2.morphologyEx(mask, cv2.MORPH_OPEN, open_k)
    return cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, close_k)


def _components(mask: np.ndarray, page_area: int, width: int, height: int) -> list[tuple[BBox, float]]:
    n, _labels, stats, _cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out: list[tuple[BBox, float]] = []
    min_area = max(180, int(page_area * MIN_AREA_RATIO))
    max_area = int(page_area * MAX_AREA_RATIO)
    for i in range(1, n):
        x, y, w, h, area = (int(stats[i, j]) for j in range(5))
        if area < min_area or area > max_area:
            continue
        if h < 6 or w < 18:
            continue
        bbox = (x, y, w, h)
        if near_border(bbox, width, height, margin=0.008) and (y < height * 0.03 or y + h > height * 0.97):
            continue
        score = min(1.0, area / max(min_area * 4, 1))
        out.append((bbox, score))
    return out


def classify_hue(hsv: np.ndarray, bbox: BBox, mask: np.ndarray) -> str:
    x, y, w, h = bbox
    roi_h = hsv[y : y + h, x : x + w, 0]
    roi_m = mask[y : y + h, x : x + w]
    pixels = roi_h[roi_m > 0]
    if pixels.size == 0:
        return "unknown"
    hue = float(np.median(pixels))
    if 20 <= hue <= 38:
        return "yellow"
    if 8 <= hue < 20:
        return "orange"
    if 40 <= hue <= 85:
        return "green"
    if hue >= 140 or hue <= 8:
        return "pink"
    return "unknown"


def detect_highlights(image: np.ndarray) -> list[Region]:
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    height, width = image.shape[:2]
    page_area = height * width
    regions: list[Region] = []
    seen: list[BBox] = []
    idx = 0
    for color, ranges in COLOR_RANGES.items():
        mask = _clean_mask(_mask_for_color(hsv, ranges))
        for bbox, score in _components(mask, page_area, width, height):
            if any(_overlap_ok(bbox, other) for other in seen):
                continue
            seen.append(bbox)
            idx += 1
            x, y, w, h = bbox
            polygon = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
            subtype = classify_hue(hsv, bbox, mask) or color
            regions.append(
                Region(
                    id=f"h-{idx:03d}",
                    kind="highlight",
                    subtype=subtype,
                    bbox=bbox,
                    polygon=polygon,
                    score=max(score, 0.5),
                )
            )
    return regions


def _overlap_ok(a: BBox, b: BBox) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    inter_w = min(ax + aw, bx + bw) - max(ax, bx)
    inter_h = min(ay + ah, by + bh) - max(ay, by)
    if inter_w <= 0 or inter_h <= 0:
        return False
    return (inter_w * inter_h) / max(aw * ah, 1) > 0.5


def ink_mask(image: np.ndarray) -> np.ndarray:
    gray = to_gray(image)
    return cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        31,
        12,
    )
