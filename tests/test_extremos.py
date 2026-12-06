"""Casos extremos del motor: entradas degeneradas y condiciones límite.

Ninguna de estas entradas debe colgar el pipeline ni inventar citas; donde
hay una marca real, debe seguir detectándose.
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from marginocr.highlights import detect_highlights
from marginocr.marks import detect_marks
from marginocr.underlines import detect_underlines
from marginocr.pipeline import process_page
from marginocr.synth import catalog, make_photo


def _png(image: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", image)
    assert ok
    return buf.tobytes()


def _page(name: str):
    return next(p for p in catalog(seed=1) if p.name == name)


def test_tiny_image_is_harmless():
    tiny = np.full((60, 45, 3), 235, dtype=np.uint8)
    result = process_page("tiny.png", image_bytes=_png(tiny), run_ocr=True)
    assert result.regions == []


def test_blank_white_page_has_no_regions():
    blank = np.full((900, 700, 3), 240, dtype=np.uint8)
    assert detect_underlines(blank) == []
    assert detect_highlights(blank) == []
    assert detect_marks(blank) == []


def test_all_black_frame_has_no_regions():
    dark = np.zeros((900, 700, 3), dtype=np.uint8)
    assert detect_underlines(dark) == []
    assert detect_highlights(dark) == []
    assert detect_marks(dark) == []


def test_overexposed_page_has_no_regions():
    washed = np.full((900, 700, 3), 253, dtype=np.uint8)
    assert detect_underlines(washed) == []
    assert detect_highlights(washed) == []


def test_noisy_page_without_marks_invents_nothing():
    rng = np.random.default_rng(5)
    page = _page("no_marks").image.astype(np.float32)
    noisy = np.clip(page + rng.normal(0.0, 14.0, page.shape), 0, 255).astype(np.uint8)
    pred = detect_underlines(noisy, None)
    assert pred == [], f"el ruido no debe inventar subrayados: {pred}"


def test_underline_survives_sensor_noise():
    page = _page("underline_pen_straight")
    photo = make_photo(page.image, seed=31)
    result = process_page("photo.png", image_bytes=_png(photo), run_ocr=False)
    underlines = [r for r in result.regions if r.kind == "underline"]
    assert underlines, "el subrayado debe sobrevivir al ruido de sensor sin OCR"


def test_grayscale_input_accepted_by_detectors():
    page = _page("underline_pencil")
    gray = cv2.cvtColor(page.image, cv2.COLOR_BGR2GRAY)
    assert gray.ndim == 2
    pred = detect_underlines(gray, page.words)
    assert pred, "los detectores deben aceptar matrices 2D"


def test_underline_without_ocr_projection_path():
    """Sin OCR: la banda por perfil de proyección debe encontrar el trazo."""
    page = _page("underline_pen_straight")
    pred = detect_underlines(page.image, None)
    assert pred, "la ruta sin OCR debe detectar el subrayado"
    assert all(r.kind == "underline" for r in pred)


def test_extreme_aspect_ratio_is_harmless():
    strip = np.full((200, 3000, 3), 238, dtype=np.uint8)
    cv2.line(strip, (200, 150), (2500, 150), (20, 24, 120), 2)
    pred = detect_underlines(strip, None)
    detected = [r for r in pred if abs(r.bbox[1] + r.bbox[3] / 2 - 151) <= 10]
    assert detected, "un subrayado en franja panorámica debe detectarse"


def test_underline_at_bottom_edge_is_rejected_by_design():
    img = np.full((900, 700, 3), 238, dtype=np.uint8)
    y = 885  # dentro del 3 % inferior: zona de sombra de borde
    cv2.line(img, (100, y), (600, y), (20, 24, 120), 2)
    assert detect_underlines(img, None) == []


def test_empty_words_list_uses_projection_path():
    page = _page("underline_pencil")
    pred = detect_underlines(page.image, [])
    assert pred, "words=[] debe activar la ruta de proyección, no vaciarse"


@pytest.mark.parametrize("seed", [0, 42])
def test_pipeline_on_noisy_photo_no_crash(seed):
    page = _page("highlight_yellow")
    photo = make_photo(page.image, seed=seed)
    result = process_page("photo.png", image_bytes=_png(photo), run_ocr=True)
    assert result.words
    assert all(r.kind in {"highlight", "underline", "circle", "margin_mark"} for r in result.regions)
