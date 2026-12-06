"""Perspectiva, sombras e iluminación sobre fotografías simuladas."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from marginocr.contract import Transform
from marginocr.perspective import MIN_DEVIATION, correct_perspective
from marginocr.pipeline import process_page
from marginocr.synth import catalog, make_photo


def _png_bytes(image: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", image)
    assert ok
    return buf.tobytes()


def _page(name: str):
    return next(p for p in catalog(seed=1) if p.name == name)


def test_flat_page_is_untouched():
    page = _page("underline_pen_straight").image
    corrected, deviation = correct_perspective(page)
    assert deviation == 0.0
    assert corrected.shape == page.shape


def test_keystoned_photo_is_corrected():
    page = _page("underline_pen_straight").image
    photo = make_photo(page, seed=7, shadow=True)
    corrected, deviation = correct_perspective(photo)
    assert deviation >= MIN_DEVIATION
    # La página corregida recupera aproximadamente el encuadre de la página.
    ph, pw = page.shape[:2]
    ch, cw = corrected.shape[:2]
    assert 0.75 <= (cw / pw) <= 1.15
    assert 0.75 <= (ch / ph) <= 1.15
    # El fondo oscuro desaparece: casi toda la imagen corregida es clara.
    gray = cv2.cvtColor(corrected, cv2.COLOR_BGR2GRAY)
    assert float(np.mean(gray > 100)) > 0.85


def test_pipeline_on_photo_finds_underline():
    page = _page("underline_pen_straight")
    photo = make_photo(page.image, seed=11, shadow=True)
    result = process_page("photo.png", image_bytes=_png_bytes(photo), run_ocr=True)
    assert result.transform is not None
    assert result.transform.perspective_corrected is True
    assert result.transform.perspective_deviation >= MIN_DEVIATION
    assert result.words, "el OCR debe leer texto tras corregir la perspectiva"
    underlines = [r for r in result.regions if r.kind == "underline"]
    assert underlines, "el subrayado debe sobrevivir a foto, sombra y perspectiva"
    assert not [r for r in result.regions if r.kind == "highlight"]


def test_pipeline_flat_synth_not_corrected(synth_by_name):
    path, _page = synth_by_name["underline_pen_straight"]
    result = process_page(path, run_ocr=False)
    assert result.transform is not None
    assert result.transform.perspective_corrected is False
    assert result.transform.perspective_deviation == 0.0


def test_transform_backcompat_with_old_json():
    old = {
        "original_width": 900,
        "original_height": 1200,
        "working_width": 900,
        "working_height": 1200,
        "deskew_angle_deg": 1.5,
        "scale": 1.0,
    }
    transform = Transform.from_dict(old)
    assert transform.perspective_corrected is False
    assert transform.perspective_deviation == 0.0
    payload = transform.to_dict()
    assert payload["perspective_corrected"] is False
    assert Transform.from_dict(payload).deskew_angle_deg == 1.5


@pytest.mark.parametrize("seed", [3, 21, 99])
def test_correction_stable_across_seeds(seed):
    page = _page("underline_pencil").image
    photo = make_photo(page, seed=seed)
    corrected, deviation = correct_perspective(photo)
    assert deviation >= MIN_DEVIATION
    gray = cv2.cvtColor(corrected, cv2.COLOR_BGR2GRAY)
    assert float(np.mean(gray > 100)) > 0.8


def test_dark_frame_without_page_is_rejected():
    blank = np.zeros((600, 450, 3), dtype=np.uint8)
    corrected, deviation = correct_perspective(blank)
    assert deviation == 0.0
    assert corrected.shape == blank.shape
