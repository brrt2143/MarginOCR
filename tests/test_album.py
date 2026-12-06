from io import BytesIO
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from urllib.parse import unquote

from PIL import Image
import pytest

from marginocr.album import cover_title, export_album
from marginocr.cli import _cmd_album
from marginocr.contract import PageResult
from marginocr.inbox import Inbox


def jpeg(color):
    buffer = BytesIO()
    with Image.new("RGB", (96, 128), color=color) as image:
        image.save(buffer, "JPEG")
    return buffer.getvalue()


def test_cover_ocr_proposes_visible_title(monkeypatch):
    words = {
        "text": ["LIBRO", "DE", "PRUEBA"], "conf": [90, 90, 90], "height": [24, 24, 24],
        "block_num": [1, 1, 1], "par_num": [1, 1, 1], "line_num": [1, 1, 1],
    }
    engine = SimpleNamespace(image_to_data=lambda *args, **kwargs: words, Output=SimpleNamespace(DICT=0))
    monkeypatch.setitem(sys.modules, "pytesseract", engine)
    assert cover_title(jpeg("white"), "spa") == "Libro de prueba"


def test_album_appends_photos_without_reexporting_quotes(tmp_path):
    cover = tmp_path / "cover.jpeg"
    first = tmp_path / "page-one.jpeg"
    second = tmp_path / "page-two.jpeg"
    for path, color in zip((cover, first, second), ("white", "yellow", "red")):
        path.write_bytes(jpeg(color))
    vault = tmp_path / "vault"
    vault.mkdir()
    inbox = Inbox(tmp_path / "data", settle_seconds=0,
                  processor=lambda path, *, lang: PageResult(str(path), None, 96, 128))
    args = SimpleNamespace(cover=cover, pages=[first], vault=vault, title="Ensayo",
                           author="Equipo de prueba", lang="spa")
    assert _cmd_album(args, inbox) == 0
    note = vault / "01 Capturar/Ensayo.md"
    note.write_text(note.read_text() + "\nApunte fuera del álbum.\n")
    args.pages = [second, first, second]
    assert _cmd_album(args, inbox) == 0
    text = note.read_text()
    links = re.findall(r"!\[[^\]]+\]\(([^)]+)\)", text)
    assert len(links) == 3
    assert { (note.parent / unquote(link)).read_bytes() for link in links } == {
        cover.read_bytes(), first.read_bytes(), second.read_bytes(),
    }
    assert "Apunte fuera del álbum." in text
    assert not (vault / "02 Ordenar").exists()
    assert len(inbox.books()) == 1


def test_album_refuses_to_claim_an_existing_note(tmp_path):
    capture = tmp_path / "01 Capturar"
    capture.mkdir()
    note = capture / "Libro.md"
    note.write_text("Apunte previo\n")
    with pytest.raises(ValueError, match="Ya existe una nota"):
        export_album(tmp_path, "a" * 32, "Libro", "", [(".jpg", jpeg("white"))])
    assert list(capture.iterdir()) == [note]
    assert note.read_text() == "Apunte previo\n"
