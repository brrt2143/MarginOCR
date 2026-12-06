from pathlib import Path

from marginocr.contract import BookInfo, BookResult, PageResult, Region, Word
from marginocr.export_md import export_book, existing_ids, quote_id


def _book(tmp_path: Path, text: str = "Cada lectura abre una rendija nueva.") -> BookResult:
    image = tmp_path / "pagina.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    # La copia de adjuntos exige imagen decodificable; se cubre en test_pipeline.
    return BookResult(
        book=BookInfo(id="el-margen", title="El margen", author="Ada"),
        pages=[
            PageResult(
                image_path=str(image),
                page_number=12,
                width=10,
                height=10,
                words=[Word(id=0, text="rendija", bbox=(0, 0, 1, 1), conf=90)],
                regions=[
                    Region(
                        id="u-001",
                        kind="underline",
                        subtype="pencil",
                        bbox=(0, 0, 1, 1),
                        text=text,
                        word_ids=[0],
                        confirmed=True,
                    )
                ],
            )
        ],
    )


def test_one_note_per_book_and_metadata(tmp_path):
    vault = tmp_path / "vault"
    (vault / "Libros").mkdir(parents=True)
    book = _book(tmp_path)
    dest = export_book(book, vault)
    body = dest.read_text(encoding="utf-8")
    assert dest == vault / "Libros" / "el-margen.md"
    assert 'title: "El margen"' in body
    assert 'author: "Ada"' in body
    assert "## Página 12" in body
    assert "> Cada lectura abre una rendija nueva." in body
    assert "subrayado (lápiz)" in body


def test_duplicate_export_does_not_repeat_quotes(tmp_path):
    vault = tmp_path / "vault"
    book = _book(tmp_path)
    dest = export_book(book, vault)
    first = dest.read_text(encoding="utf-8")
    export_book(book, vault)
    second = dest.read_text(encoding="utf-8")
    qid = quote_id(12, "Cada lectura abre una rendija nueva.")
    assert first.count(qid) == 1
    assert second.count(qid) == 1
    assert existing_ids(second) == {qid}


def test_preserves_user_notes(tmp_path):
    vault = tmp_path / "vault"
    dest = vault / "Libros" / "el-margen.md"
    dest.parent.mkdir(parents=True)
    dest.write_text("# Apunte manual\n\nNo borrar.\n", encoding="utf-8")
    export_book(_book(tmp_path), vault)
    body = dest.read_text(encoding="utf-8")
    assert "No borrar." in body
    assert "rendija" in body


def test_second_page_appends(tmp_path):
    vault = tmp_path / "vault"
    book = _book(tmp_path)
    export_book(book, vault)
    book.pages[0].page_number = 13
    book.pages[0].regions[0].text = "El margen guarda lo que el texto calla."
    dest = export_book(book, vault)
    body = dest.read_text(encoding="utf-8")
    assert "## Página 12" in body
    assert "## Página 13" in body
    assert body.count("marginocr:id=") == 2
