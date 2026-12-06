"""Imagen de diagnóstico con regiones. No modifica el original."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .contract import PageResult
from .io import save_image

COLORS = {
    "highlight": (0, 180, 255),
    "underline": (80, 80, 80),
    "circle": (255, 0, 180),
    "margin_mark": (0, 128, 255),
}
SUBTYPE = {
    "yellow": (0, 220, 255),
    "green": (0, 180, 0),
    "pink": (180, 0, 255),
    "orange": (0, 140, 255),
    "pencil": (90, 90, 90),
    "pen": (150, 60, 20),
}


def render_diagnosis(
    image: np.ndarray, page: PageResult, *, region_ids: bool = False, word_boxes: bool = True,
    hide_manual_underlines: bool = False,
) -> np.ndarray:
    canvas = image.copy()
    for index, region in enumerate(page.regions, start=1):
        if hide_manual_underlines and (region.kind, region.subtype) == ("underline", "manual"):
            continue
        color = SUBTYPE.get(region.subtype, COLORS.get(region.kind, (0, 0, 255)))
        x, y, w, h = region.bbox
        thickness = 2 if region.confirmed else 1
        cv2.rectangle(canvas, (x, y), (x + w, y + h), color, thickness)
        label = str(index) if region_ids else f"{region.kind[:2]}:{region.subtype}"
        cv2.putText(canvas, label, (x, max(12, y - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, color, 1, cv2.LINE_AA)
    if word_boxes:
        for word in page.words:
            x, y, w, h = word.bbox
            cv2.rectangle(canvas, (x, y), (x + w, y + h), (40, 160, 40), 1)
    return canvas


def save_diagnosis(image: np.ndarray, page: PageResult, dest: str | Path) -> Path:
    return save_image(dest, render_diagnosis(image, page))
