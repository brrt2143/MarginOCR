"""Deteccion de resaltadores por color (HSV) y union de trazos por linea."""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from .colors import COLOR_RANGES, DIAGNOSTIC_BGR, FAMILY_ORDER, classify_hue


@dataclass
class DetectionConfig:
    min_saturation: int = 60
    min_value: int = 100
    relaxed_saturation: int = 35
    relaxed_value: int = 80
    min_area_frac: float = 6e-5
    max_area_frac: float = 0.40
    close_width_frac: float = 0.014
    merge_gap_frac: float = 0.010
    min_height: int = 4
    min_width: int = 10


@dataclass
class RawRegion:
    bbox: tuple[int, int, int, int]
    color: str
    score: float
    area_px: int
    extra: dict = field(default_factory=dict)


def _components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    n, _labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    boxes = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        boxes.append((x, y, w, h, area))
    return boxes


def _merge_same_color(boxes: list[tuple[int, int, int, int]], max_gap: int) -> list[tuple[int, int, int, int]]:
    """Une cajas de la misma familia separadas verticalmente por poco margen
    (un resaltado que abarca varias lineas aparece como varios componentes)."""
    boxes = sorted(boxes, key=lambda b: (b[1], b[0]))
    merged: list[list[int]] = []
    for x, y, w, h in boxes:
        placed = False
        for m in merged:
            mx, my, mw, mh = m
            horiz_overlap = min(mx + mw, x + w) - max(mx, x)
            gap = max(my, y) - min(my + mh, y + h)
            if horiz_overlap > 0 and gap <= max_gap:
                nx, ny = min(mx, x), min(my, y)
                m[2] = max(mx + mw, x + w) - nx
                m[3] = max(my + mh, y + h) - ny
                m[0], m[1] = nx, ny
                placed = True
                break
        if not placed:
            merged.append([x, y, w, h])
    # Segunda pasada: la union puede habilitar nuevos merges.
    changed = True
    while changed:
        changed = False
        for i in range(len(merged)):
            for j in range(i + 1, len(merged)):
                ax, ay, aw, ah = merged[i]
                bx, by, bw, bh = merged[j]
                horiz_overlap = min(ax + aw, bx + bw) - max(ax, bx)
                gap = max(ay, by) - min(ay + ah, by + bh)
                if horiz_overlap > 0 and gap <= max_gap:
                    nx, ny = min(ax, bx), min(ay, by)
                    merged[i] = [nx, ny, max(ax + aw, bx + bw) - nx, max(ay + ah, by + bh) - ny]
                    merged.pop(j)
                    changed = True
                    break
            if changed:
                break
    return [(m[0], m[1], m[2], m[3]) for m in merged]


def detect_highlights(bgr: np.ndarray, cfg: DetectionConfig | None = None) -> list[RawRegion]:
    """Detecta regiones resaltadas. Devuelve cajas en coordenadas de la imagen."""
    cfg = cfg or DetectionConfig()
    h, w = bgr.shape[:2]
    page_area = float(h * w)
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    close_w = max(15, int(w * cfg.close_width_frac))
    kernel_close = cv2.getStructuringElement(cv2.MORPH_RECT, (close_w, 5))
    kernel_open = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    covered = np.zeros((h, w), dtype=bool)
    regions: list[RawRegion] = []

    def collect(mask: np.ndarray, color: str, relaxed: bool) -> None:
        nonlocal covered
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel_close)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel_open)
        min_area = max(250.0, cfg.min_area_frac * page_area * (2.0 if relaxed else 1.0))
        for x, y, bw, bh, area in _components(mask):
            if area < min_area or bh < cfg.min_height or bw < cfg.min_width:
                continue
            if area > cfg.max_area_frac * page_area or bh > 0.6 * h:
                continue
            score = float(mask[y:y + bh, x:x + bw].mean()) / 255.0
            regions.append(RawRegion(bbox=(x, y, bw, bh), color=color, score=round(score, 4), area_px=area))
            covered |= mask.astype(bool)

    for family in FAMILY_ORDER:
        mask = np.zeros((h, w), dtype=np.uint8)
        for lo, hi in COLOR_RANGES[family]:
            lower = np.array([lo, cfg.min_saturation, cfg.min_value], dtype=np.uint8)
            upper = np.array([hi, 255, 255], dtype=np.uint8)
            mask |= cv2.inRange(hsv, lower, upper)
        collect(mask, family, relaxed=False)

    # Colores "otros": saturacion relajada para resaltadores palidos o no listados.
    sat, val = hsv[:, :, 1].astype(int), hsv[:, :, 2].astype(int)
    relaxed = ((sat >= cfg.relaxed_saturation) & (val >= cfg.relaxed_value) & ~covered).astype(np.uint8) * 255
    for x, y, bw, bh, _area in _components(relaxed):
        if _area < max(400.0, cfg.min_area_frac * page_area * 2.0) or bh < cfg.min_height or bw < cfg.min_width:
            continue
        patch = hsv[y:y + bh, x:x + bw]
        med_hue = float(np.median(patch[:, :, 0][patch[:, :, 1] >= cfg.relaxed_saturation])) if (patch[:, :, 1] >= cfg.relaxed_saturation).any() else -1.0
        family = classify_hue(med_hue) if med_hue >= 0 else "other"
        regions.append(RawRegion(bbox=(x, y, bw, bh), color=family if family != "other" else "other",
                                 score=0.5, area_px=_area, extra={"median_hue": med_hue}))

    # Union de trazos por familia.
    max_gap = max(4, int(h * cfg.merge_gap_frac))
    by_color: dict[str, list[tuple[int, int, int, int]]] = {}
    for r in regions:
        by_color.setdefault(r.color, []).append(r.bbox)
    result: list[RawRegion] = []
    for color, boxes in by_color.items():
        for x, y, bw, bh in _merge_same_color(boxes, max_gap):
            result.append(RawRegion(bbox=(x, y, bw, bh), color=color, score=0.9 if color in DIAGNOSTIC_BGR and color != "other" else 0.5,
                                    area_px=bw * bh))
    result.sort(key=lambda r: (r.bbox[1], r.bbox[0]))
    return result
