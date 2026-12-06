import re
from dataclasses import replace
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest

from test_book_notes_web import _guardar, _login, _photo_named, _plain_processor, _process

from marginocr.inbox import Inbox
from marginocr.web import create_app


@pytest.fixture
def library(tmp_path):
    inbox = Inbox(tmp_path, settle_seconds=0, processor=_plain_processor)
    book = inbox.add_book("Cuaderno de Música", "Inés Núñez")
    other = inbox.add_book("Atlas")
    for name, book_id in (("siete.png", book), ("setenta-y-siete.png", book), ("atlas.png", other)):
        inbox.receive_upload(_photo_named(name), name, book_id)
    jobs = _process(inbox, 3)

    client = create_app(inbox, token="demo-token").test_client()
    csrf = _login(client)
    _guardar(client, csrf, jobs["siete.png"], 7, [
        ("approved", "Un árbol al margen.", "Crítica lúcida."),
        ("pending", "Secreto borrador.", "Reflexión pendiente."),
    ])
    _guardar(client, csrf, jobs["setenta-y-siete.png"], 77, [
        ("approved", "Registro en tinta al margen.", ""),
        ("rejected", "Descartada manuscrita.", "Reflexión rechazada."),
    ])
    _guardar(client, csrf, jobs["atlas.png"], 77, [
        ("approved", "El margen del atlas.", ""),
        ("rejected", "", ""),
    ])
    return client, book, jobs["siete.png"]["id"]


def _body(client, path, *, query=None):
    response = client.get(path, query_string=query)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _links(document):
    return [urlsplit(unescape(href)) for href in re.findall(r'href="([^"]+)"', document)]


def _link(document, path, *, query=None, fragment=""):
    return next(link.geturl() for link in _links(document)
                if link.path == path and parse_qs(link.query) == (query or {})
                and link.fragment == fragment and not (link.netloc or link.scheme))


def test_search_across_book_quote_and_comment_fields(library):
    client, book, _ = library
    index = _body(client, "/notas")
    assert "2 citas aprobadas" in index
    assert "2 fotos transcritas" in index

    query = "mUsIcA INES"
    books = _body(client, "/notas", query={"q": query})
    _link(books, f"/libros/{book}/notas", query={"q": [query]})
    assert "Cuaderno de Música" in books
    assert "Atlas" not in books

    quote = _body(client, "/notas", query={"q": "  ines    arbol  "})
    assert "Un árbol al margen." in quote
    assert "Registro en tinta al margen." not in quote

    comment = _body(client, "/notas", query={"q": "CRITICA LUCIDA"})
    assert "Crítica lúcida." in comment
    assert "Comentario" in comment
    assert "Crítica lúcida." in _body(client, "/notas", query={"q": "arbol critica"})

    for query in ("secreto", "descartada", "pendiente", "rechazada", "¡¿?!"):
        empty = _body(client, "/notas", query={"q": query})
        assert "Sin coincidencias" in empty, query
        assert "Cuaderno de Música" not in empty, query
        assert not any(link.fragment.startswith("cita-") for link in _links(empty)), query


def test_search_page_filter_is_exact(library):
    client, _, _ = library
    page = _body(client, "/notas", query={"q": "margen página 7"})
    assert "Un árbol al margen." in page
    assert "Página 77" not in page
    assert "Registro en tinta al margen." not in page
    assert "El margen del atlas." not in page


def test_search_preserves_navigation_and_whole_book_export(library):
    client, book, job = library
    query = "página 7 & árbol"
    results = _body(client, "/notas", query={"q": query})
    book_path = f"/libros/{book}/notas"
    anchor = f"cita-{job}-r-0"
    saved_query = {"q": [query]}
    reader_link = _link(results, book_path, query=saved_query, fragment=anchor)
    reader = _body(client, reader_link)
    assert f'id="{anchor}"' in reader
    _link(reader, "/notas", query=saved_query)

    photo_path = f"/fotos/{job}"
    photo_link = _link(reader, photo_path, query={**saved_query, "desde": ["notas"], "cita": ["r-0"]},
                       fragment="foto-cita")
    photo = _body(client, photo_link)
    assert photo.index('id="foto-cita"') < photo.index("Fotografía y contornos detectados") < photo.index('id="r-0"')
    assert 'href="#r-0">Editar esta cita' in photo
    _link(photo, book_path, query=saved_query, fragment=anchor)
    unknown_region = _body(client, photo_path, query={"q": query, "desde": "notas", "cita": "https://invalid.test"})
    _link(unknown_region, book_path, query=saved_query, fragment="book-transcriptions")

    download = client.get(_link(reader, f"{book_path}.md"))
    assert download.status_code == 200
    assert download.mimetype == "text/markdown"
    assert "attachment" in download.headers["Content-Disposition"]
    markdown = download.get_data(as_text=True)
    for text in ("# Cuaderno de Música", "> Un árbol al margen.", "> Registro en tinta al margen."):
        assert text in markdown
    for text in ("Secreto borrador.", "Descartada manuscrita.", "El margen del atlas."):
        assert text not in markdown


def test_search_caps_results_and_mentions_truncation(tmp_path):
    def processor(path, *, lang):
        page = _plain_processor(path, lang=lang)
        page.regions = [replace(page.regions[0], id=f"r-{index}") for index in range(41)]
        return page

    inbox = Inbox(tmp_path, settle_seconds=0, processor=processor)
    book = inbox.add_book("Cuaderno")
    inbox.receive_upload(_photo_named("muchas-citas.png"), "muchas-citas.png", book)
    jobs = _process(inbox, 1)
    client = create_app(inbox, token="demo-token").test_client()
    csrf = _login(client)
    _guardar(client, csrf, jobs["muchas-citas.png"], 7,
             [("approved", f"Límite de citas {index}.", "") for index in range(41)])

    matches = _body(client, "/notas", query={"q": "limite"})
    anchors = {link.fragment for link in _links(matches) if link.fragment.startswith("cita-")}
    assert len(anchors) == 40
    assert "primeras 40 citas" in matches
