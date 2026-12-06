"""Bibliographic search, stable exports and optional reading-note detail."""
import pytest

from marginocr.inbox import Inbox
from marginocr.review import Review
from test_book_notes_web import _photo_named, _plain_processor, _process


@pytest.fixture
def library_04(tmp_path):
    inbox = Inbox(tmp_path / "state", settle_seconds=0, processor=_plain_processor)
    book_id = inbox.add_book("Música del árbol", "Inés Núñez", edition="Segunda edición revisada",
                             isbn="978-0-306-40615-7", tags="Poesía, México")
    inbox.receive_upload(_photo_named("pagina.png"), "pagina.png", book_id)
    job = _process(inbox, 1)["pagina.png"]
    vault = tmp_path / "vault"
    vault.mkdir()
    review = Review(inbox, vault)
    review.save(job["id"], 0, 7, {
        "r-0": {"state": "approved", "text": "Un árbol en música.", "comment": "Crítica lúcida."},
        "r-1": {"state": "rejected", "text": "Secreto descartado.", "comment": "No publicar."},
    })
    book = next(b for b in inbox.books() if b["id"] == book_id)
    return review, book, job


@pytest.mark.parametrize("query", ["segunda EDICION", "978-0-306-40615-7", "9780306406157",
                                  "ISBN 978-0-306-40615-7", "poesia mexico", "música INÉS"])
def test_bibliographic_search_and_approved_only(library_04, query):
    review, book, _ = library_04
    books, matches, truncated = review.search_notes(query)
    assert [b["id"] for b in books] == [book["id"]]
    assert len(matches) == 1
    assert matches[0]["excerpt"] == "Un árbol en música."
    assert not truncated
    assert review.search_notes("secreto")[1] == []
    assert review.search_notes("no publicar")[1] == []


def test_metadata_search_preserves_exact_spanish_page_filter(library_04):
    review, _, _ = library_04
    assert len(review.search_notes("poesía página 7")[1]) == 1
    assert review.search_notes("poesía página 77") == ([], [], False)


def test_search_requires_an_exact_complete_isbn(library_04):
    review, book, _ = library_04
    second = review.inbox.add_book(book["title"], book["author"], isbn="9780306406515")
    assert review.search_notes("978-0-306-40615-8") == ([], [], False)
    assert review.search_notes("9780306406") == ([], [], False)
    assert review.search_notes("ISBN 978-0-306-40615-8 página 7") == ([], [], False)
    assert [b["id"] for b in review.search_notes("9-7-8-0-3-0-6-4-0-6-5-1-5")[0]] == [second]
    matches = review.search_notes("978-0-306-40615-7 página 7 árbol")[1]
    assert [match["book"]["id"] for match in matches] == [book["id"]]


@pytest.mark.parametrize("query", ["ISBN 0-8044-2957-X", "080442957x"])
def test_search_accepts_isbn_10_check_letter(library_04, query):
    review, book, _ = library_04
    review.inbox.update_book(book["id"], book["title"], isbn="0-8044-2957-X")
    assert [match["id"] for match in review.search_notes(query)[0]] == [book["id"]]


def test_markdown_optional_metadata_and_detail(library_04):
    review, book, _ = library_04
    name, default = review.book_markdown(book["id"])
    assert name == "música-del-árbol-notas.md"
    assert default.startswith('---\nedition: "Segunda edición revisada"\n')
    assert 'isbn: "9780306406157"' in default
    assert 'tags: ["Poesía", "México"]' in default
    assert "## Página 7" in default
    assert "**Comentario:** Crítica lúcida." in default
    assert "descartado" not in default
    assert review.book_markdown(book["id"])[1] == default
    for include_page in (True, False):
        for include_comments in (True, False):
            _, markdown = review.book_markdown(book["id"], include_page=include_page,
                                               include_comments=include_comments)
            assert ("## Página 7" in markdown) == include_page
            assert ("**Comentario:**" in markdown) == include_comments
            assert markdown.count("> Un árbol en música.") == 1


def test_markdown_without_metadata_keeps_original_format(library_04):
    review, book, _ = library_04
    review.inbox.update_book(book["id"], book["title"], book["author"])
    assert review.book_markdown(book["id"])[1] == (
        "# Música del árbol\n\nAutor: Inés Núñez\n\n## Página 7\n\n"
        "> Un árbol en música.\n\n**Comentario:** Crítica lúcida.\n")


def test_code_export_rename_keeps_path_user_frontmatter_and_distill_link(library_04):
    review, book, _ = library_04
    path = review.export(book["id"])
    original = path.read_text()
    edited = original.replace('title: "Música del árbol"', 'title: "Mi ficha personal"\ncustom: true')
    path.write_text(edited)
    distill_path = review.export(book["id"], distill=True)
    link_before = distill_path.read_text()
    review.inbox.update_book(book["id"], "Título nuevo", book["author"])
    assert review.export(book["id"]) == path
    assert review.export(book["id"], distill=True) == distill_path
    assert distill_path.read_text() == link_before
    assert path.read_text() == edited
    assert len(list(path.parent.glob("*.md"))) == 1
    assert path.read_text().count("marginocr:id=") == 1
