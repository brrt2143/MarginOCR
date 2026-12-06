"""Operaciones de cajas y polígonos usadas por detectores y asociación."""

from __future__ import annotations

from .contract import BBox


def clip_bbox(bbox: BBox, width: int, height: int) -> BBox:
    x, y, w, h = bbox
    x2 = min(width, max(0, x + w))
    y2 = min(height, max(0, y + h))
    x = min(max(0, x), width)
    y = min(max(0, y), height)
    return int(x), int(y), int(max(0, x2 - x)), int(max(0, y2 - y))


def bbox_from_points(xs: list[int], ys: list[int]) -> BBox:
    x1, x2 = min(xs), max(xs)
    y1, y2 = min(ys), max(ys)
    return int(x1), int(y1), int(x2 - x1 + 1), int(y2 - y1 + 1)


def expand(bbox: BBox, dx: int, dy: int, width: int, height: int) -> BBox:
    x, y, w, h = bbox
    return clip_bbox((x - dx, y - dy, w + 2 * dx, h + 2 * dy), width, height)


def center(bbox: BBox) -> tuple[float, float]:
    x, y, w, h = bbox
    return x + w / 2.0, y + h / 2.0


def area(bbox: BBox) -> int:
    return max(0, bbox[2]) * max(0, bbox[3])


def intersection(a: BBox, b: BBox) -> BBox | None:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1 = max(ax, bx)
    y1 = max(ay, by)
    x2 = min(ax + aw, bx + bw)
    y2 = min(ay + ah, by + bh)
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2 - x1, y2 - y1


def iou(a: BBox, b: BBox) -> float:
    inter = intersection(a, b)
    if inter is None:
        return 0.0
    union = area(a) + area(b) - area(inter)
    if union <= 0:
        return 0.0
    return area(inter) / union


def x_overlap_ratio(a: BBox, b: BBox) -> float:
    ax, _, aw, _ = a
    bx, _, bw, _ = b
    overlap = min(ax + aw, bx + bw) - max(ax, bx)
    denom = min(aw, bw)
    if denom <= 0 or overlap <= 0:
        return 0.0
    return overlap / denom


def contains_point(bbox: BBox, px: float, py: float) -> bool:
    x, y, w, h = bbox
    return x <= px <= x + w and y <= py <= y + h


def near_border(bbox: BBox, width: int, height: int, margin: float = 0.02) -> bool:
    x, y, w, h = bbox
    mx, my = width * margin, height * margin
    return x <= mx or y <= my or x + w >= width - mx or y + h >= height - my
