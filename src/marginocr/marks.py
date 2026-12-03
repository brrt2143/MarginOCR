"""Círculos y marcas de margen.

HoughCircles sobre la página completa rodea letras y produce decenas de
falsos positivos. Se descarta. Se mantienen contornos de alta
circularidad del tamaño de una palabra y manchas compactas en márgenes.
"""

from __future__ import annotations

import cv2
import numpy as np

from .contract import Region, Word
from .geometry import center, contains_point
from .preprocess import normalize_illumination, to_gray


def detect_marks(image: np.ndarray, words: list[Word] | None = None) -> list[Region]:
    gray = to_gray(image)
    height, width = gray.shape
    norm = normalize_illumination(gray)
    words = words or []
    regions: list[Region] = []
    regions.extend(_round_contours(norm, width, height, words))
    regions.extend(_margin_blobs(norm, width, height, words))
    return regions


def _round_contours(gray: np.ndarray, width: int, height: int, words: list[Word]) -> list[Region]:
    edges = cv2.Canny(gray, 50, 140)
    edges = cv2.dilate(edges, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    out: list[Region] = []
    idx = 0
    for contour in contours:
        area = cv2.contourArea(contour)
        peri = cv2.arcLength(contour, True)
        if area < 180 or peri < 40:
            continue
        circularity = 4 * np.pi * area / (peri * peri)
        if circularity < 0.62:
            continue
        (_cx, _cy), radius = cv2.minEnclosingCircle(contour)
        if radius < 12 or radius > min(width, height) * 0.08:
            continue
        x = int(_cx - radius)
        y = int(_cy - radius)
        d = int(2 * radius)
        bbox = (x, y, d, d)
        if words:
            inside = [w for w in words if contains_point(bbox, *center(w.bbox))]
            if not 1 <= len(inside) <= 2:
                continue
        idx += 1
        out.append(
            Region(
                id=f"c-{idx:03d}",
                kind="circle",
                subtype="pen",
                bbox=bbox,
                polygon=[[int(_cx), int(_cy)]],
                score=float(circularity),
            )
        )
        if idx >= 8:
            break
    return out


def _margin_blobs(gray: np.ndarray, width: int, height: int, words: list[Word]) -> list[Region]:
    left = int(width * 0.10)
    right = int(width * 0.90)
    if words:
        xs = [w.bbox[0] for w in words]
        x2s = [w.bbox[0] + w.bbox[2] for w in words]
        left = min(left, max(12, int(np.min(xs)) - 18))
        right = max(right, min(width - 12, int(np.max(x2s)) + 18))
    binary = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        21,
        10,
    )
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    n, _labels, stats, _cents = cv2.connectedComponentsWithStats(binary, connectivity=8)
    out: list[Region] = []
    idx = 0
    for i in range(1, n):
        x, y, w, h, area = (int(stats[i, j]) for j in range(5))
        if area < 20 or area > 400:
            continue
        if w > 28 or h > 24:
            continue
        in_left = x + w <= left
        in_right = x >= right
        if not (in_left or in_right):
            continue
        if w / max(h, 1) > 3.5 or h / max(w, 1) > 4:
            continue
        idx += 1
        out.append(
            Region(
                id=f"m-{idx:03d}",
                kind="margin_mark",
                subtype="pen" if float(np.mean(gray[y : y + h, x : x + w])) < 90 else "pencil",
                bbox=(x, y, w, h),
                polygon=[[x, y], [x + w, y + h]],
                score=0.45,
            )
        )
    return out
