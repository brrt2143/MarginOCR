import re
import shutil
import subprocess
from io import BytesIO
from pathlib import Path

import pytest

pytest.importorskip("flask")

from marginocr.cli import main
from marginocr.contract import PageResult, Region
from marginocr.inbox import Inbox
from marginocr.web import create_app

PHOTO = Path(__file__).resolve().parents[1] / "fixtures/synth/highlight_yellow.png"


def _csrf(response):
    return re.search(rb'name="csrf" value="([^"]+)"', response.data)[1].decode()


def _login(client):
    assert client.get("/").status_code == 303
    response = client.get("/acceso")
    assert client.post("/acceso", data={"csrf": _csrf(response), "token": "demo-token"}).status_code == 303
    return _csrf(client.get("/"))


def test_receipt_to_review_to_markdown(tmp_path):
    if not shutil.which("tesseract"):
        pytest.skip("Tesseract no está instalado")
    languages = subprocess.check_output(["tesseract", "--list-langs"], text=True).splitlines()
    if not {"spa", "eng"}.issubset(languages):
        pytest.skip("Se requieren los idiomas spa y eng de Tesseract")

    root, vault = tmp_path / "state", tmp_path / "vault"
    vault.mkdir()
    inbox = Inbox(root, settle_seconds=0)
    app = create_app(inbox, token="demo-token", vault=vault)
    client = app.test_client()
    csrf = _login(client)
    assert client.post("/libros", data={"csrf": csrf, "title": "Lecturas del margen", "author": "Ada"}).status_code == 303
    book_id = inbox.active_book()
    assert book_id

    staged = tmp_path / "telefono.png"
    shutil.copyfile(PHOTO, staged)
    assert main(["publish", "--data-dir", str(root), "--book-id", book_id, str(staged)]) == 0
    with inbox.worker():
        inbox.scan()
        inbox.scan()
        assert inbox.process_next()

    job, = inbox.jobs()
    assert job["status"] == "review"
    assert job["book_id"] == book_id
    assert Path(job["original_path"]).read_bytes() == staged.read_bytes()
    assert not list(vault.rglob("*.md"))

    detail = f"/fotos/{job['id']}"
    assert client.get(detail + "/imagen").mimetype == "image/jpeg"
    assert b"N\xc3\xbamero de p\xc3\xa1gina" in client.get(detail).data
    assert client.post(f"/libros/{book_id}/exportar", data={"csrf": csrf}).status_code == 400
    assert not list(vault.rglob("*.md"))

    regions = job["result"]["regions"]
    assert regions and any(region["text"] for region in regions)
    form = {"csrf": csrf, "revision": "0", "page_number": "42"}
    for index, _ in enumerate(regions):
        form.update({f"state_{index}": "rejected", f"text_{index}": "Cita rechazada", f"comment_{index}": ""})
    form.update(state_0="approved", text_0="La lectura deja huellas.", comment_0="Contrastada con el ejemplar.")
    assert client.post(detail + "/revision", data=form).status_code == 303
    assert client.post(detail + "/revision", data=form).status_code == 409

    for _ in range(2):
        assert client.post(f"/libros/{book_id}/exportar", data={"csrf": csrf}).status_code == 303
    note, = (vault / "02 Ordenar").glob("*.md")
    body = note.read_text(encoding="utf-8")
    assert "## Página 42" in body
    assert body.count("> La lectura deja huellas.") == 1
    assert "Contrastada con el ejemplar." in body
    assert "Cita rechazada" not in body
    assert not list(vault.rglob("*.png"))

    note.write_text(body + "\nApunte escrito en Obsidian.\n", encoding="utf-8")
    assert client.post(f"/libros/{book_id}/destilar", data={"csrf": csrf}).status_code == 303
    distill, = (vault / "03 Destilar/Libros por destilar").glob("*.md")
    assert note.stem in distill.read_text(encoding="utf-8")
    assert "Apunte escrito en Obsidian." in note.read_text(encoding="utf-8")

    form.update(revision="1", text_0="Cita corregida nuevamente.")
    assert client.post(detail + "/revision", data=form).status_code == 303
    assert client.post(f"/libros/{book_id}/exportar", data={"csrf": csrf}).status_code == 303
    updated = note.read_text(encoding="utf-8")
    assert "Cita corregida nuevamente." in updated
    assert "La lectura deja huellas." not in updated


def test_browser_upload_keeps_the_explicit_book(tmp_path):
    inbox = Inbox(tmp_path, settle_seconds=0)
    book_a = inbox.add_book("A")
    book_b = inbox.add_book("B")
    inbox.select_book(book_b)
    app = create_app(inbox, token="demo-token", allow_upload=True)
    client = app.test_client()
    csrf = _login(client)

    data = {"csrf": csrf, "book_id": book_a, "photo": (BytesIO(PHOTO.read_bytes()), "android.png")}
    assert client.post("/subir", data=data).status_code == 303
    with inbox.worker():
        inbox.scan()
        inbox.scan()
    job, = inbox.jobs()
    assert job["book_id"] == book_a


def test_web_authentication_and_csrf(tmp_path):
    inbox = Inbox(tmp_path)
    client = create_app(inbox, token="demo-token").test_client()
    assert client.get("/fotos/1/imagen").status_code == 303
    assert client.get("/bandeja/fotos").status_code == 303
    assert client.get("/", headers={"Host": "example.invalid"}).status_code == 400
    assert client.get("/acceso").headers["Referrer-Policy"] == "same-origin"
    assert client.post("/acceso", data={"token": "demo-token"}).status_code == 403
    csrf = _login(client)
    payload = {"csrf": csrf, "title": "A"}
    assert client.post("/libros", data=payload, headers={"Origin": "http://example.invalid"}).status_code == 403
    assert client.post("/subir", data={"csrf": csrf}).status_code == 404
    assert not inbox.books()


def test_quick_assignment_uses_the_book_displayed_in_the_button(tmp_path):
    inbox = Inbox(tmp_path, settle_seconds=0)
    book_a = inbox.add_book("Azul")
    book_b = inbox.add_book("Verde")
    inbox.select_book(book_a)
    inbox.receive_upload(BytesIO(PHOTO.read_bytes()), "android.png", None)
    inbox.scan()
    job, = inbox.jobs()
    detail = f"/fotos/{job['id']}"

    client = create_app(inbox, token="demo-token").test_client()
    csrf = _login(client)
    old_form = client.get(detail).get_data(as_text=True)
    assert f'name="book_id" value="{book_a}">Asignar a «Azul»' in old_form

    assert client.post("/libro-activo", data={"csrf": csrf, "book_id": book_b}).status_code == 303
    assert client.post(detail + "/asignar", data={"csrf": csrf, "book_id": book_a}).status_code == 303
    assert inbox.active_book() == book_b
    assert inbox.get_job(job["id"])["book_id"] == book_a
    assert client.post(detail + "/asignar", data={"csrf": csrf, "book_id": book_b}).status_code == 409
    assert inbox.get_job(job["id"])["book_id"] == book_a


def test_review_keeps_corrections_on_error_and_can_open_next_photo(tmp_path):
    def processor(path, *, lang):
        region = Region("region", "highlight", "yellow", (0, 0, 10, 10), text="Texto OCR")
        return PageResult(str(path), None, 10, 10, regions=[region])

    inbox = Inbox(tmp_path, settle_seconds=0, processor=processor)
    book = inbox.add_book("Azul")
    inbox.select_book(book)
    for filename in ("highlight_yellow.png", "underline_pencil.png"):
        inbox.receive_upload(BytesIO(PHOTO.with_name(filename).read_bytes()), filename, book)
    with inbox.worker():
        inbox.scan()
        assert inbox.process_next() and inbox.process_next()
    first, second = inbox.jobs()
    detail = f"/fotos/{first['id']}"

    client = create_app(inbox, token="demo-token").test_client()
    csrf = _login(client)
    assert "Guardar y ver siguiente" in client.get(detail).get_data(as_text=True)
    form = {"csrf": csrf, "revision": "0", "page_number": "", "state_0": "approved",
            "text_0": "Cita corregida <libro>", "comment_0": "Nota.", "continue": "next"}
    rejected = client.post(detail + "/revision", data=form)
    assert rejected.status_code == 400
    assert "Cita corregida &lt;libro&gt;" in rejected.get_data(as_text=True)

    form["page_number"] = "42"
    saved = client.post(detail + "/revision", data=form)
    assert saved.status_code == 303
    assert saved.location.endswith(f"/fotos/{second['id']}")
    queue = client.get("/bandeja/fotos").get_data(as_text=True)
    assert "Por revisar" in queue and "Revisada" in queue


def test_reusing_a_secret_key_keeps_the_signed_session_after_restart(tmp_path):
    inbox = Inbox(tmp_path)
    secret_key = b"demo key for local test only"
    first = create_app(inbox, token="demo-token", secret_key=secret_key).test_client()
    _login(first)
    cookie = first.get_cookie("marginocr_session")

    restarted = create_app(inbox, token="demo-token", secret_key=secret_key).test_client()
    restarted.set_cookie(cookie.key, cookie.value)
    assert restarted.get("/").status_code == 200
    rotated = create_app(inbox, token="demo-token").test_client()
    rotated.set_cookie(cookie.key, cookie.value)
    assert rotated.get("/").status_code == 303


@pytest.mark.parametrize("target", ["folder", "note"])
def test_export_refuses_vault_symlinks(tmp_path, target):
    vault = tmp_path / "vault"
    vault.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "untouched.md"
    sentinel.write_text("Conservar\n", encoding="utf-8")

    inbox = Inbox(tmp_path / "state")
    book_id = inbox.add_book("Demo")
    orden = vault / "02 Ordenar"
    if target == "folder":
        orden.symlink_to(outside, target_is_directory=True)
    else:
        orden.mkdir()
        (orden / f"demo-{book_id}.md").symlink_to(sentinel)

    client = create_app(inbox, token="demo-token", vault=vault).test_client()
    csrf = _login(client)
    assert client.post(f"/libros/{book_id}/exportar", data={"csrf": csrf}).status_code == 409
    assert sentinel.read_text(encoding="utf-8") == "Conservar\n"
    assert list(outside.iterdir()) == [sentinel]


def test_bracket_range_is_reviewed_before_export(tmp_path):
    from marginocr.contract import Word

    def processor(path, *, lang):
        words = [Word(index, text, (index * 20, 10, 18, 18), 95.0)
                 for index, text in enumerate(("Antes", "[Pasaje", "seleccionado.]", "Después"))]
        return PageResult(str(path), None, 100, 50, words=words)

    inbox = Inbox(tmp_path / "state", settle_seconds=0, processor=processor)
    vault = tmp_path / "vault"
    vault.mkdir()
    book = inbox.add_book("Libro de control")
    inbox.receive_upload(BytesIO(PHOTO.read_bytes()), "paper.png", book)
    with inbox.worker():
        inbox.scan()
        assert inbox.process_next()
    job, = inbox.jobs()
    client = create_app(inbox, token="demo-token", vault=vault).test_client()
    csrf = _login(client)
    detail = f"/fotos/{job['id']}"
    bracket_url = detail + "/corchetes"

    form = {"csrf": csrf, "first_word": "1", "last_word": "2"}
    preview_url = bracket_url + "/vista"
    assert create_app(inbox, token="demo-token").test_client().get(preview_url).status_code == 303
    assert 'data-suggestion' in client.get(detail).get_data(as_text=True)
    assert client.get(preview_url, query_string={"first_word": 1, "last_word": 2}).json == {
        "text": "Pasaje seleccionado.", "words": [1, 2],
    }
    assert client.get(preview_url, query_string={"first_word": 2, "last_word": 1}).status_code == 400
    assert not inbox.get_job(job["id"])["result"]["regions"]
    assert client.post(bracket_url, data={**form, "first_word": "3"}).status_code == 400
    assert client.post(bracket_url, data={**form, "last_word": "500"}).status_code == 400
    for _ in range(2):
        assert client.post(bracket_url, data=form).status_code == 303
    assert "data-suggestion" not in client.get(detail).get_data(as_text=True)
    regions = inbox.get_job(job["id"])["result"]["regions"]
    assert [(r["kind"], r["word_ids"], r["text"]) for r in regions] == [
        ("bracket", [1, 2], "Pasaje seleccionado."),
    ]
    assert client.post(f"/libros/{book}/exportar", data={"csrf": csrf}).status_code == 400
    assert client.post(detail + "/revision", data={
        "csrf": csrf, "revision": "0", "page_number": "13", "state_0": "approved",
        "text_0": "Pasaje seleccionado.", "comment_0": "",
    }).status_code == 303
    assert client.post(f"/libros/{book}/exportar", data={"csrf": csrf}).status_code == 303
    note, = (vault / "02 Ordenar").glob("*.md")
    body = note.read_text()
    assert body.count("Pasaje seleccionado.") == 1
    assert "Antes" not in body and "Después" not in body
