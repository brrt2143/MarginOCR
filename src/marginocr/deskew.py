"""Corrección de inclinación conservadora con Hough."""

from __future__ import annotations

import cv2
import numpy as np


def _iter_hough(lines: np.ndarray | None):
    if lines is None:
        return
    for item in lines:
        x1, y1, x2, y2 = np.asarray(item).reshape(-1)[:4]
        yield int(x1), int(y1), int(x2), int(y2)


def estimate_skew_deg(gray: np.ndarray) -> float:
    edges = cv2.Canny(gray, 50, 150)
    min_len = max(40, gray.shape[1] // 8)
    lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=np.pi / 180,
        threshold=40,
        minLineLength=min_len,
        maxLineGap=12,
    )
    angles: list[float] = []
    for x1, y1, x2, y2 in _iter_hough(lines):
        angle = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        if abs(angle) > 45:
            continue
        angles.append(angle)
    if len(angles) < 3:
        return 0.0
    return float(np.median(angles))


def rotate_bound(image: np.ndarray, angle_deg: float) -> np.ndarray:
    if abs(angle_deg) < 1e-3:
        return image
    h, w = image.shape[:2]
    center = (w / 2.0, h / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    cos = abs(matrix[0, 0])
    sin = abs(matrix[0, 1])
    nw = int(h * sin + w * cos)
    nh = int(h * cos + w * sin)
    matrix[0, 2] += nw / 2.0 - center[0]
    matrix[1, 2] += nh / 2.0 - center[1]
    return cv2.warpAffine(
        image,
        matrix,
        (nw, nh),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def deskew(image: np.ndarray, max_angle: float = 12.0) -> tuple[np.ndarray, float]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    angle = estimate_skew_deg(gray)
    if abs(angle) < 0.6 or abs(angle) > max_angle:
        return image, 0.0
    return rotate_bound(image, angle), angle
