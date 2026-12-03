from __future__ import annotations

from pathlib import Path

import pytest

from marginocr.io import save_image
from marginocr.synth import catalog


@pytest.fixture(scope="session")
def synth_pages(tmp_path_factory: pytest.TempPathFactory) -> list[tuple[Path, object]]:
    root = tmp_path_factory.mktemp("synth")
    written = []
    for page in catalog(seed=1):
        path = root / f"{page.name}.png"
        save_image(path, page.image)
        written.append((path, page))
    return written


@pytest.fixture
def synth_by_name(synth_pages):
    return {page.name: (path, page) for path, page in synth_pages}
