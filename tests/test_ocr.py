import shutil

import pytest

from marginocr.ocr import ocr_words


pytestmark = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract no está en PATH")


def test_tesseract_reads_synthetic_spanish(synth_by_name):
    _path, page = synth_by_name["no_marks"]
    words = ocr_words(page.image, lang="spa+eng", min_conf=20)
    blob = " ".join(w.text.lower() for w in words)
    assert words
    assert "memoria" in blob or "lectura" in blob or "margen" in blob
