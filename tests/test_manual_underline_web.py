from urllib.parse import parse_qs, urlsplit

from test_book_notes_web import _column_processor, _guardar, _login, _photo_named, _process

from marginocr.contract import PageResult, Word
from marginocr.inbox import Inbox
from marginocr.web import create_app


def _unmarked_page(path, *, lang):
    words = [Word(index, text, (10 + index * 50, 12, 44, 18), 95.0, ocr_line=0)
             for index, text in enumerate(("Antes", "[Cada", "palabra", "cuenta.]", "Después"))]
    return PageResult(str(path), None, 275, 46, words=words)


def test_underline_becomes_one_editable_quote_in_the_selected_book(tmp_path):
    inbox = Inbox(tmp_path, settle_seconds=0, processor=_unmarked_page)
    target = inbox.add_book("Libro elegido", "Ana")
    other = inbox.add_book("Otro libro")
    inbox.select_book(other)
    inbox.receive_upload(_photo_named("pagina-limpia.png"), "pagina-limpia.png", target)
    job = _process(inbox, 1)["pagina-limpia.png"]
    original = inbox.read_original(job)
    client = create_app(inbox, token="demo-token").test_client()
    csrf = _login(client)
    detail = f"/fotos/{job['id']}"
    mark = detail + "/subrayado"
    backwards = {"first_word": 3, "last_word": 1}

    preview = client.get(mark + "/vista", query_string=backwards)
    assert preview.status_code == 200 and preview.json == {"text": "[Cada palabra cuenta.]", "words": [1, 2, 3]}
    assert not inbox.get_job(job["id"])["result"]["regions"]

    response = client.post(mark + "?desde=notas&q=palabra", data={**backwards, "csrf": csrf})
    assert response.status_code == 303
    location = urlsplit(response.location)
    assert location.path == detail and location.fragment == "underline-manual-1-3"
    assert parse_qs(location.query) == {"desde": ["notas"], "q": ["palabra"]}
    assert client.post(mark, data={"first_word": 1, "last_word": 3, "csrf": csrf}).status_code == 303
    saved = inbox.get_job(job["id"])
    region, = saved["result"]["regions"]
    assert (region["kind"], region["subtype"], region["text"], region["word_ids"]) == (
        "underline", "manual", "[Cada palabra cuenta.]", [1, 2, 3]
    )
    assert (inbox.read_original(job), saved["book_id"]) == (original, target)

    download = f"/libros/{target}/notas.md"
    assert client.get(download).status_code == 400
    corrected = "Cada palabra cuenta en este libro."
    _guardar(client, csrf, saved, 8, [("approved", corrected, "")])
    body = client.get(download).get_data(as_text=True)
    assert "# Libro elegido" in body and "## Página 8" in body and f"> {corrected}" in body
    assert "Antes" not in body and "[Cada" not in body
    assert client.get(f"/libros/{other}/notas.md").status_code == 400


def test_underline_does_not_cross_columns_or_mutate_on_bad_input(tmp_path):
    inbox = Inbox(tmp_path, settle_seconds=0, processor=_column_processor)
    inbox.receive_upload(_photo_named("columnas.png"), "columnas.png", None)
    job = _process(inbox, 1)["columnas.png"]
    endpoint = f"/fotos/{job['id']}/subrayado"
    client = create_app(inbox, token="demo-token").test_client()
    assert client.get(endpoint + "/vista", query_string={"first_word": 0, "last_word": 1}).status_code == 303
    csrf = _login(client)

    assert client.post(endpoint, data={"first_word": 0, "last_word": 1}).status_code == 403
    for first, last in ((0, 5), (7, 0), (0, 999), ("", 1)):
        data = {"first_word": first, "last_word": last}
        assert client.get(endpoint + "/vista", query_string=data).status_code == 400
        assert client.post(endpoint, data={**data, "csrf": csrf}).status_code == 400
    assert inbox.get_job(job["id"])["result"]["regions"] == []

    preview = client.get(endpoint + "/vista", query_string={"first_word": 1, "last_word": 1})
    assert preview.status_code == 200
    assert preview.json == {"text": "una", "words": [1]}
