from marginocr.export_json import dump_book, load_book
from marginocr.export_md import export_book
from marginocr.pipeline import process_book, process_page


def test_process_page_uses_injected_words(synth_by_name):
    path, page = synth_by_name["underline_pencil"]
    result = process_page(path, page_number=4, words=page.words, run_ocr=False)
    assert result.page_number == 4
    assert result.transform is not None
    assert result.transform.scale == 1.0
    confirmed = [r for r in result.regions if r.confirmed]
    assert any(r.kind == "underline" for r in confirmed)


def test_book_json_and_vault(synth_by_name, tmp_path):
    path, page = synth_by_name["mixed"]
    book = process_book(
        [path],
        title="Bitácora",
        author="Nerea",
        first_page=7,
        words_per_page=[page.words],
        run_ocr=False,
    )
    json_path = tmp_path / "bitacora.json"
    dump_book(book, json_path)
    loaded = load_book(json_path)
    assert loaded.book.title == "Bitácora"
    vault = tmp_path / "obsidian"
    note = export_book(loaded, vault)
    body = note.read_text(encoding="utf-8")
    assert "Bitácora" in body
    assert "## Página 7" in body
    attachments = list((vault / "Adjuntos" / "marginocr").rglob("*"))
    assert any(p.is_file() for p in attachments)
