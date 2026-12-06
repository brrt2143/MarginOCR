"""OCR local con Tesseract. spa+eng. No envía imágenes a ningún servicio."""

from __future__ import annotations

import cv2
import numpy as np

from .contract import Word
from .preprocess import normalize_illumination, to_gray


def _tesseract_data(rgb: np.ndarray, lang: str) -> dict:
    try:
        import pytesseract
    except ImportError as exc:
        raise RuntimeError(
            "Falta pytesseract. Activa .venv e instala dependencias (ver README)."
        ) from exc

    return pytesseract.image_to_data(rgb, lang=lang, output_type=pytesseract.Output.DICT)


def ocr_words(
    image: np.ndarray, lang: str = "spa+eng", min_conf: float = 35.0, *, data_reader=None,
) -> list[Word]:
    # La normalización aplana el papel antes de la binarización de Tesseract.
    # Así el borde oscuro de una foto corregida no elimina el texto completo.
    gray = normalize_illumination(to_gray(image))
    rgb = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
    data = (data_reader or _tesseract_data)(rgb, lang)
    words: list[Word] = []
    wid = 0
    lines = {}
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
        line = None
        if "ocr_line" in data:
            line = data["ocr_line"][i]
        elif all(key in data for key in ("block_num", "par_num", "line_num")):
            key = tuple(data[column][i] for column in ("block_num", "par_num", "line_num"))
            line = lines.setdefault(key, len(lines))
        words.append(Word(id=wid, text=text, bbox=(x, y, w, h), conf=conf, ocr_line=line))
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
