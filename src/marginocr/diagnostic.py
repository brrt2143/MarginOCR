"""Imagen de diagnostico: regiones y palabras marcadas sobre la pagina corregida."""

from __future__ import annotations

import cv2
import numpy as np

from .colors import DIAGNOSTIC_BGR
from .ocr import OcrWord
from .detect import RawRegion


def render_diagnostic(bgr: np.ndarray, regions: list[RawRegion],
                      words: list[OcrWord], assignment: list[object]) -> np.ndarray:
    canvas = bgr.copy()
    for word, region in zip(words, assignment):
        if region is None:
            continue
        x, y, w, h = word.bbox
        cv2.rectangle(canvas, (x, y), (x + w, y + h), (200, 200, 200), 1)
    for i, region in enumerate(regions):
        x, y, w, h = region.bbox
        color = DIAGNOSTIC_BGR.get(region.color, (255, 255, 255))
        cv2.rectangle(canvas, (x, y), (x + w, y + h), color, 3)
        label = f"r{i + 1}:{region.color}"
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
        ty = max(th + 6, y - 6)
        cv2.rectangle(canvas, (x, ty - th - 6), (x + tw + 6, ty), color, -1)
        cv2.putText(canvas, label, (x + 3, ty - 3), cv2.FONT_HERSHEY_SIMPLEX,
                    0.6, (0, 0, 0), 2, cv2.LINE_AA)
    return canvas


def write_diagnostic(canvas: np.ndarray, path) -> "Path":
    from pathlib import Path
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), canvas)
    return path
