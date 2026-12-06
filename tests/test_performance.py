"""Presupuesto de tiempo y memoria por página en CPU.

Umbrales holgados para detectar regresiones groseras (10x) sin volver la
prueba inestable en máquinas lentas.
"""

from __future__ import annotations

import resource
import tempfile
import time
from pathlib import Path

import pytest

from marginocr.io import save_image
from marginocr.pipeline import process_page
from marginocr.synth import catalog

# Máximos admitidos por página (ms). Referencia medida: ~165 / ~800.
BUDGET_NO_OCR_MS = 2000.0
BUDGET_OCR_MS = 8000.0
# Pico de RSS admitido para el proceso de pruebas (MB). Referencia: ~200.
BUDGET_RSS_MB = 1200.0


@pytest.fixture(scope="module")
def bench_pages(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    root = tmp_path_factory.mktemp("bench")
    paths = []
    for page in catalog(seed=1):
        path = root / f"{page.name}.png"
        save_image(path, page.image)
        paths.append(path)
    return paths


def test_page_time_without_ocr_within_budget(bench_pages):
    worst = 0.0
    for path in bench_pages:
        t0 = time.perf_counter()
        process_page(path, run_ocr=False)
        worst = max(worst, (time.perf_counter() - t0) * 1000.0)
    assert worst <= BUDGET_NO_OCR_MS, f"{worst:.0f} ms supera el presupuesto sin OCR"


def test_page_time_with_ocr_within_budget(bench_pages):
    worst = 0.0
    for path in bench_pages[:3]:
        t0 = time.perf_counter()
        process_page(path, run_ocr=True)
        worst = max(worst, (time.perf_counter() - t0) * 1000.0)
    assert worst <= BUDGET_OCR_MS, f"{worst:.0f} ms supera el presupuesto con OCR"


def test_peak_rss_within_budget():
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    assert rss_mb <= BUDGET_RSS_MB, f"pico de RSS {rss_mb:.0f} MB supera el presupuesto"


def test_high_resolution_input_scales_down(bench_pages):
    """Una foto de 4000 px entra por working_image y no dispara el tiempo."""
    import cv2
    import numpy as np

    big = cv2.resize(
        cv2.imread(str(bench_pages[0]), cv2.IMREAD_COLOR), (4000, 3000),
        interpolation=cv2.INTER_CUBIC,
    )
    ok, buf = cv2.imencode(".png", big)
    assert ok
    t0 = time.perf_counter()
    result = process_page("big.png", image_bytes=buf.tobytes(), run_ocr=False)
    elapsed = (time.perf_counter() - t0) * 1000.0
    assert result.transform is not None and result.transform.scale < 1.0
    assert elapsed <= BUDGET_NO_OCR_MS
