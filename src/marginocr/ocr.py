"""OCR local con Tesseract. spa+eng. No envía imágenes a ningún servicio."""

from __future__ import annotations

import cv2
import numpy as np

from .contract import Word
from .preprocess import to_gray


def ocr_words(image: np.ndarray, lang: str = "spa+eng", min_conf: float = 35.0) -> list[Word]:
    try:
        import pytesseract
    except ImportError as exc:
        raise RuntimeError(
            "Falta pytesseract. Activa .venv e instala dependencias (ver README)."
        ) from exc

    gray = to_gray(image)
    rgb = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
    data = pytesseract.image_to_data(rgb, lang=lang, output_type=pytesseract.Output.DICT)
    words: list[Word] = []
    wid = 0
    n = len(data["text"])
    for i in range(n):
        text = (data["text"][i] or "").strip()
        if not text:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = 0.0
        if conf < min_conf:
            continue
        x, y, w, h = (int(data[k][i]) for k in ("left", "top", "width", "height"))
        if w < 4 or h < 6:
            continue
        words.append(Word(id=wid, text=text, bbox=(x, y, w, h), conf=conf))
        wid += 1
    assign_line_ids(words)
    return words


def assign_line_ids(words: list[Word]) -> None:
    if not words:
        return
    ordered = sorted(words, key=lambda w: (w.bbox[1] + w.bbox[3] / 2.0, w.bbox[0]))
    heights = [w.bbox[3] for w in ordered]
    gap = max(8.0, float(np.median(heights)) * 0.55)
    line = 0
    prev_cy = ordered[0].bbox[1] + ordered[0].bbox[3] / 2.0
    for word in ordered:
        cy = word.bbox[1] + word.bbox[3] / 2.0
        if cy - prev_cy > gap:
            line += 1
        word.line_id = line
        prev_cy = cy
