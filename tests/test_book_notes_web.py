import re
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, PngImagePlugin

pytest.importorskip("flask")

from marginocr.contract import PageResult, Region, Word
from marginocr.inbox import Inbox
from marginocr.web import create_app

PHOTO = Path(__file__).resolve().parents[1] / "fixtures/synth/highlight_yellow.png"


def _plain_processor(path, *, lang):
    words = [Word(index, text, (index * 20, 10, 18, 18), 92.0)
             for index, text in enumerate(("Antes", "Cita", "marcada", "por", "el", "resaltado.", "Después"))]
    regions = [
        Region("r-0", "highlight", "yellow", (20, 8, 110, 22), word_ids=[1, 2, 3, 4, 5],
               text="Cita marcada por el resaltado."),
        Region("r-1", "underline", "pen", (20, 34, 80, 20), word_ids=[1, 2],
               text="Cita subrayada sin decidir."),
    ]
    return PageResult(str(path), None, 160, 40, words=words, regions=regions)


def _column_processor(path, *, lang):
    words = [
        Word(0, "Izquierda", (10, 10, 60, 18), 93.0, ocr_line=0),
        Word(1, "una", (74, 10, 26, 18), 93.0, ocr_line=0),
        Word(2, "Izquierda", (10, 50, 60, 18), 93.0, ocr_line=1),
        Word(3, "dos", (74, 50, 26, 18), 93.0, ocr_line=1),
        Word(4, "Derecha", (140, 10, 58, 18), 93.0, ocr_line=2),
        Word(5, "una", (202, 10, 26, 18), 93.0, ocr_line=2),
        Word(6, "Derecha", (140, 50, 58, 18), 93.0, ocr_line=3),
        Word(7, "dos", (202, 50, 26, 18), 93.0, ocr_line=3),
    ]
    return PageResult(str(path), None, 240, 80, words=words)


def _csrf(response):
    return re.search(rb'name="csrf" value="([^"]+)"', response.data)[1].decode()


def _login(client):
    assert client.get("/").status_code == 303
    response = client.get("/acceso")
    assert client.post("/acceso", data={"csrf": _csrf(response), "token": "demo-token"}).status_code == 303
    return _csrf(client.get("/"))


def _process(inbox, total):
    with inbox.worker():
        inbox.scan()
        inbox.scan()
        for _ in range(total):
            assert inbox.process_next()
    return {job["name"]: job for job in inbox.jobs()}


def _photo_named(name):
    output = BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Fixture", name)
    with Image.open(PHOTO) as image:
        image.save(output, format="PNG", pnginfo=metadata)
    output.seek(0)
    return output


def _guardar(client, csrf, job, page_number, decisions):
    form = {"csrf": csrf, "revision": "0",
            "page_number": "" if page_number is None else str(page_number)}
    for index, (state, text, comment) in enumerate(decisions):
        form[f"state_{index}"] = state
        form[f"text_{index}"] = text
        form[f"comment_{index}"] = comment
    response = client.post(f"/fotos/{job['id']}/revision", data=form)
    assert response.status_code == 303


def test_notas_routes_require_a_session(tmp_path):
    inbox = Inbox(tmp_path, settle_seconds=0, processor=_plain_processor)
    client = create_app(inbox, token="demo-token").test_client()
    for url in ("/notas", "/libros/ajeno/notas", "/fotos/1/transcripcion", "/libros/ajeno/notas.md"):
        assert client.get(url).status_code == 303

    _login(client)
    vacio = inbox.add_book("Libro vacío")
    assert client.get("/libros/ajeno/notas").status_code == 404
    assert client.get("/libros/ajeno/notas.md").status_code == 404
    assert client.get(f"/libros/{vacio}/notas").status_code == 200
    assert client.get(f"/libros/{vacio}/notas.md").status_code == 400


def test_editar_ficha_y_descargar_desde_la_biblioteca(tmp_path):
    inbox = Inbox(tmp_path, settle_seconds=0, processor=_plain_processor)
    uno = inbox.add_book("Cuaderno", "Amalia", edition="Primera")
    dos = inbox.add_book("Cuaderno", "Amalia", edition="Segunda")
    inbox.receive_upload(_photo_named("edicion-dos.png"), "edicion-dos.png", dos)
    job = _process(inbox, 1)["edicion-dos.png"]
    client = create_app(inbox, token="demo-token").test_client()
    url = f"/libros/{dos}/ficha?q=martes"
    fields = {"title": "Cuaderno nuevo", "author": "Amalia", "edition": "Segunda",
              "isbn": "978-0-306-40615-7", "tags": "Martes, Lectura"}
    assert client.post(url, data=fields).status_code == 303
    csrf = _login(client)
    assert client.post(url, data=fields).status_code == 403
    _guardar(client, csrf, job, 17, [
        ("approved", "Palabras guardadas desde la foto.", "Un comentario literario."),
        ("rejected", "Pasaje descartado.", ""),
    ])

    invalid = client.post(url, data={**fields, "csrf": csrf, "isbn": "971"})
    assert invalid.status_code == 400
    assert b'value="Cuaderno nuevo"' in invalid.data
    assert b'role="alert"' in invalid.data
    assert client.get("/notas?q=martes").data.find(b"Cuaderno nuevo") == -1

    response = client.post(url, data={**fields, "csrf": csrf}, follow_redirects=True)
    assert response.status_code == 200
    assert "q=martes" in response.request.url
    assert b"Ficha guardada." in response.data
    assert b"9780306406157" in response.data
    assert b"Palabras guardadas desde la foto." in response.data
    assert b'Ver cita en la foto' in response.data
    assert client.get("/notas?q=Primera").data.find(uno.encode()) >= 0

    markdown = client.get(f"/libros/{dos}/notas.md?pagina=0&comentarios=0").get_data(as_text=True)
    assert "Palabras guardadas desde la foto." in markdown
    assert "Un comentario literario." not in markdown
    assert "Pasaje descartado." not in markdown
    assert "Página 17" not in markdown


def test_notas_counts_unicode_and_download(tmp_path):
    inbox = Inbox(tmp_path, settle_seconds=0, processor=_plain_processor)
    uno = inbox.add_book("Cálido Ñandú", "Aurora Ñ")
    dos = inbox.add_book("Breve tratado", "Bruno Díaz")
    vacio = inbox.add_book("Libro vacío")
    for name, book in (("pagina-doce-a.png", uno), ("pagina-doce-b.png", uno),
                       ("pagina-doce-c.png", uno),
                       ("pagina-siete.png", uno), ("otro-libro.png", dos), ("suelta.png", None)):
        inbox.receive_upload(_photo_named(name), name, book)
    jobs = _process(inbox, 6)

    client = create_app(inbox, token="demo-token").test_client()
    csrf = _login(client)
    _guardar(client, csrf, jobs["pagina-doce-a.png"], 12, [
        ("approved", "Cita repetida en dos fotos.", ""),
        ("pending", "Cita pendiente a propósito.", ""),
    ])
    _guardar(client, csrf, jobs["pagina-doce-b.png"], 12, [
        ("approved", "Cita repetida en dos fotos.", ""),
        ("rejected", "Cita rechazada a propósito.", ""),
    ])
    _guardar(client, csrf, jobs["pagina-doce-c.png"], 12, [
        ("approved", "Cita repetida en dos fotos.", "Otra lectura de la misma cita."),
        ("rejected", "", ""),
    ])
    _guardar(client, csrf, jobs["pagina-siete.png"], 7, [
        ("approved", "Cita temprana de la página siete.", "Contraste: Ñoño."),
        ("rejected", "", ""),
    ])
    _guardar(client, csrf, jobs["otro-libro.png"], 3, [
        ("approved", "Cita de otro libro.", ""),
        ("rejected", "", ""),
    ])

    index = client.get("/notas").get_data(as_text=True)
    assert "Cálido Ñandú" in index and "Aurora Ñ" in index
    assert "3 citas aprobadas" in index and "4 fotos transcritas" in index
    assert "1 cita aprobada" in index and "1 foto transcrita" in index
    assert "0 citas aprobadas" in index
    assert "suelta.png" in index

    notas = client.get(f"/libros/{uno}/notas").get_data(as_text=True)
    assert "Cita temprana de la página siete." in notas
    assert "Contraste: Ñoño." in notas
    assert notas.index("Página 7") < notas.index("Página 12")
    assert notas.count("Cita repetida en dos fotos.") == 2
    assert "Otra lectura de la misma cita." in notas
    ausentes = ("Cita pendiente a propósito.", "Cita rechazada a propósito.",
                "Cita de otro libro.", "Cita marcada por el resaltado.")
    for texto in ausentes:
        assert texto not in notas

    descarga = client.get(f"/libros/{uno}/notas.md")
    assert descarga.status_code == 200
    assert descarga.mimetype == "text/markdown"
    assert descarga.mimetype_params["charset"] == "utf-8"
    assert "attachment" in descarga.headers["Content-Disposition"]
    assert "notas.md" in descarga.headers["Content-Disposition"]
    cuerpo = descarga.get_data(as_text=True)
    assert "# Cálido Ñandú" in cuerpo and "Autor: Aurora Ñ" in cuerpo
    assert cuerpo.index("## Página 7") < cuerpo.index("## Página 12")
    assert "> Cita temprana de la página siete." in cuerpo
    assert cuerpo.count("> Cita repetida en dos fotos.") == 2
    assert "**Comentario:** Contraste: Ñoño." in cuerpo
    assert "**Comentario:** Otra lectura de la misma cita." in cuerpo
    for texto in ausentes:
        assert texto not in cuerpo

    assert "> Cita de otro libro." in client.get(f"/libros/{dos}/notas.md").get_data(as_text=True)
    assert client.get(f"/libros/{vacio}/notas.md").status_code == 400


def test_transcripcion_orders_native_lines_across_two_columns(tmp_path):
    inbox = Inbox(tmp_path, settle_seconds=0, processor=_column_processor)
    inbox.receive_upload(BytesIO(PHOTO.read_bytes()), "columnas.png", None)
    client = create_app(inbox, token="demo-token").test_client()
    _login(client)
    with inbox.worker():
        inbox.scan()
        job, = inbox.jobs()
        assert client.get(f"/fotos/{job['id']}/transcripcion").status_code == 400
        assert inbox.process_next()
    texto = client.get(f"/fotos/{job['id']}/transcripcion").get_data(as_text=True)
    for renglon in ("Izquierda una", "Izquierda dos", "Derecha una", "Derecha dos"):
        assert renglon in texto
    # Sin aprobación alguna, el orden del HTML sigue los renglones nativos del
    # OCR (columna completa primero), no el orden geométrico entre columnas.
    assert texto.index("Izquierda una") < texto.index("Izquierda dos") < \
        texto.index("Derecha una") < texto.index("Derecha dos")
