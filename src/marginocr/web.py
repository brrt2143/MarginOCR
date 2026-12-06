"""Interfaz móvil local. Las fotos y las revisiones requieren sesión."""

from __future__ import annotations

import secrets
import tempfile
from collections.abc import Callable
from io import BytesIO
from pathlib import Path

import cv2
from flask import Flask, Request, Response, abort, flash, redirect, render_template, request, send_from_directory
from flask import send_file, session, url_for

from .contract import PageResult
from .deskew import rotate_bound
from .diagnose import render_diagnosis
from .inbox import Inbox
from .io import decode_bgr
from .passages import bracket_suggestions, bracket_text, prepare_passage, transcript_lines
from .perspective import correct_perspective
from .pipeline import rotate_quarter
from .preprocess import working_image
from .review import SEARCH_QUERY_LIMIT, Review, ReviewConflict

STATUSES = {"queued": "En cola", "running": "Procesando", "review": "Para revisar", "error": "Error de OCR"}


def _review_status(job, done):
    if job["status"] != "review":
        return STATUSES[job["status"]], False
    total = len(job["result"]["regions"])
    if not total:
        return "Sin marcas", False
    if done >= total:
        return "Revisada", False
    if done:
        return f"{done} de {total} citas revisadas", True
    return STATUSES["review"], True


def create_app(inbox: Inbox, *, token: str, host: str = "127.0.0.1",
               vault: Path | None = None, allow_upload: bool = False,
               secret_key: bytes | None = None, allow_album: bool = False,
               worker_notice: Callable[[], str | None] | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.update(
        SECRET_KEY=secret_key if secret_key is not None else secrets.token_bytes(32),
        TRUSTED_HOSTS=[host, "localhost"] if host == "127.0.0.1" else [host],
        SESSION_COOKIE_NAME="marginocr_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        MAX_CONTENT_LENGTH=inbox.max_bytes + 512 * 1024 if allow_upload else 2 * 1024 * 1024,
        MAX_FORM_MEMORY_SIZE=2 * 1024 * 1024,
        MAX_FORM_PARTS=8,
    )

    class UploadRequest(Request):
        def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
            return tempfile.SpooledTemporaryFile(max_size=512 * 1024, mode="w+b", dir=inbox.root)

    app.request_class = UploadRequest
    review = Review(inbox, vault)

    def book_context():
        books = {book["id"]: book for book in inbox.books()}
        return books, books.get(inbox.active_book())

    def notes_query():
        return request.args.get("q", "").strip()[:SEARCH_QUERY_LIMIT]

    def notes_origin(job):
        if request.args.get("desde") != "notas" or job["book_id"] is None:
            return {}
        region = request.args.get("cita", "")
        if not any(item["id"] == region for item in (job["result"] or {}).get("regions", ())):
            region = None
        return {"desde": "notas", "q": notes_query() or None, "cita": region}

    def queue_context(books, active):
        counts = review.reviewed_counts()
        photos = []
        for job in reversed(inbox.jobs()):
            label, pending = _review_status(job, counts.get(job["id"], 0))
            photos.append({"job": job, "label": label, "pending": pending})
        if active:
            photos.sort(key=lambda photo: photo["job"]["book_id"] not in (active["id"], None))
        return {
            "photos": photos, "books": books, "rejections": inbox.rejections()[:15],
            "worker_notice": worker_notice() if worker_notice is not None else None,
        }

    def next_review(job, active):
        counts = review.reviewed_counts()
        preferred = job["book_id"] if job["book_id"] is not None else (active and active["id"])
        unassigned = None
        for candidate in inbox.jobs():
            candidate_id = candidate["id"]
            if candidate_id == job["id"] or not _review_status(candidate, counts.get(candidate_id, 0))[1]:
                continue
            if candidate["book_id"] == preferred:
                return candidate_id
            if candidate["book_id"] is None and unassigned is None:
                unassigned = candidate_id
        return unassigned

    @app.before_request
    def authorize():
        if request.endpoint in {"asset", None}:
            return
        if request.endpoint != "login" and not session.get("authorized"):
            return redirect(url_for("login"), code=303)
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                abort(403)
            csrf = request.form.get("csrf", "").encode()
            if not session.get("csrf") or not secrets.compare_digest(csrf, session["csrf"].encode()):
                abort(403)

    @app.after_request
    def headers(response):
        response.headers.update({
            "Cache-Control": "no-store",
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'self'; img-src 'self'; script-src 'self'; connect-src 'self'; "
                "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
            ),
            "Referrer-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff",
        })
        return response

    @app.errorhandler(KeyError)
    def missing(_error):
        return render_template("marginocr.html", view="error", message="No se encontró el libro o la fotografía."), 404

    @app.errorhandler(ValueError)
    def invalid(error):
        status = 409 if isinstance(error, ReviewConflict) else 400
        return render_template("marginocr.html", view="error", message=str(error)), status

    @app.get("/recursos/<any(marginocr.css,marginocr.js,'marginocr-icon.png'):name>")
    def asset(name):
        return send_from_directory(Path(app.root_path) / "templates", name)

    @app.route("/acceso", methods=["GET", "POST"])
    def login():
        session.setdefault("csrf", secrets.token_urlsafe(24))
        if request.method == "POST":
            if not secrets.compare_digest(request.form.get("token", "").encode(), token.encode()):
                return render_template("marginocr.html", view="login", invalid=True), 403
            session.clear()
            session.update(authorized=True, csrf=secrets.token_urlsafe(24))
            return redirect(url_for("index"), code=303)
        return render_template("marginocr.html", view="login")

    @app.post("/salir")
    def logout():
        session.clear()
        return redirect(url_for("login"), code=303)

    @app.get("/")
    def index():
        books, active = book_context()
        return render_template(
            "marginocr.html", view="index", active=active, inbox_directory=inbox.directory,
            allow_upload=allow_upload, has_vault=vault is not None, allow_album=allow_album,
            **queue_context(books, active),
        )

    @app.get("/bandeja/fotos")
    def photo_list():
        return render_template("photos.html", **queue_context(*book_context()))

    @app.get("/notas")
    def notes_index():
        query = notes_query()
        if query:
            books, matches, more = review.search_notes(query)
            return render_template("marginocr.html", view="notes", query=query,
                                   book_matches=books, matches=matches, more_matches=more)
        library, unassigned = review.notes_library()
        return render_template("marginocr.html", view="notes", query="",
                               library=library, unassigned=unassigned)

    @app.get("/libros/<book_id>/notas")
    def book_notes(book_id):
        book, notes, transcriptions = review.book_notes(book_id)
        return render_template("marginocr.html", view="book_notes", book=book,
                               notes=notes, transcriptions=transcriptions, query=notes_query())

    @app.post("/libros/<book_id>/ficha")
    def edit_book(book_id):
        fields = book_fields()
        try:
            inbox.update_book(book_id, **fields)
        except ValueError as error:
            book, notes, transcriptions = review.book_notes(book_id)
            return render_template("marginocr.html", view="book_notes", book=book,
                                   notes=notes, transcriptions=transcriptions, query=notes_query(),
                                   book_form=fields, book_error=str(error)), 400
        flash("Ficha guardada.")
        return redirect(url_for("book_notes", book_id=book_id, q=notes_query() or None), code=303)

    @app.get("/libros/<book_id>/notas.md")
    def download_book_markdown(book_id):
        name, markdown = review.book_markdown(
            book_id, include_page=request.args.get("pagina") != "0",
            include_comments=request.args.get("comentarios") != "0",
        )
        return send_file(BytesIO(markdown.encode("utf-8")), mimetype="text/markdown",
                         as_attachment=True, download_name=name)

    def book_fields():
        return {name: request.form.get(name, "") for name in ("title", "author", "edition", "isbn", "tags")}

    @app.post("/libros")
    def add_book():
        fields = book_fields()
        try:
            book_id = inbox.add_book(**fields)
        except ValueError as error:
            books, active = book_context()
            return render_template(
                "marginocr.html", view="index", active=active, inbox_directory=inbox.directory,
                allow_upload=allow_upload, has_vault=vault is not None, allow_album=allow_album,
                book_form=fields, book_error=str(error), **queue_context(books, active),
            ), 400
        inbox.select_book(book_id)
        return redirect(url_for("index"), code=303)

    @app.post("/libro-activo")
    def select_book():
        inbox.select_book(request.form.get("book_id", ""))
        return redirect(url_for("index"), code=303)

    @app.post("/subir")
    def upload():
        if not allow_upload:
            abort(404)
        photo = request.files.get("photo")
        if photo is None or not photo.filename:
            raise ValueError("Selecciona una fotografía JPEG o PNG.")
        inbox.receive_upload(photo.stream, photo.filename, request.form.get("book_id") or None)
        flash("Fotografía recibida. Actualiza la bandeja en unos segundos.")
        return redirect(url_for("index"), code=303)

    @app.get("/fotos/<int:job_id>")
    def job_page(job_id):
        return render_job(inbox.get_job(job_id))

    @app.get("/fotos/<int:job_id>/transcripcion")
    def transcription(job_id):
        job = inbox.get_job(job_id)
        if job["status"] != "review":
            raise ValueError("Espera a que termine el OCR para leer la transcripción.")
        result = PageResult.from_dict(job["result"])
        books, _ = book_context()
        return render_template("marginocr.html", view="transcription", job=job,
                               book=books.get(job["book_id"]), lines=transcript_lines(result.words),
                               query=notes_query(), origin=notes_origin(job))

    def render_job(job, *, draft=None, error=None, status=200):
        books, active = book_context()
        saved = review.get(job["id"])
        done = sum(entry["state"] in {"approved", "rejected"} for entry in saved["decisions"].values())
        label, _ = _review_status(job, done)
        next_id = next_review(job, active) if job["status"] == "review" else None
        suggestions = []
        if job["status"] == "review":
            result = PageResult.from_dict(job["result"])
            existing = {region.id for region in result.regions}
            for words in bracket_suggestions(result.words):
                first, last = words[0].id, words[-1].id
                if f"bracket-{first}-{last}" not in existing:
                    suggestions.append({"first": first, "last": last, "text": bracket_text(words)})
        origin = notes_origin(job)
        book_back = None
        back_to_quote = False
        if origin and job["book_id"] in books:
            cite = origin["cita"]
            back_to_quote = saved["decisions"].get(cite, {}).get("state") == "approved"
            anchor = f"cita-{job['id']}-{cite}" if back_to_quote else (
                "book-quotes" if cite else "book-transcriptions"
            )
            book_back = url_for("book_notes", book_id=job["book_id"], q=origin["q"], _anchor=anchor)
        return render_template("marginocr.html", view="job", job=job, books=books, active=active,
                               saved=draft if draft is not None else saved, label=label,
                               next_id=next_id, error=error, status=status, suggestions=suggestions,
                               origin=origin, book_back=book_back, back_to_quote=back_to_quote,
                               unsaved=draft is not None), status

    @app.get("/fotos/<int:job_id>/imagen")
    def preview(job_id):
        job = inbox.get_job(job_id)
        try:
            image = decode_bgr(inbox.read_original(job))
        except OSError:
            return Response("El original no está disponible.", status=409, mimetype="text/plain")
        if job["status"] == "review":
            result = PageResult.from_dict(job["result"])
            if result.transform:
                image = rotate_quarter(image, result.transform.quarter_turn)
                image, _ = working_image(image)
                if result.transform.perspective_corrected:
                    image, _ = correct_perspective(image)
                image = rotate_bound(image, result.transform.deskew_angle_deg)
            else:
                image, _ = working_image(image)
            # El visor dibuja los subrayados manuales junto a sus palabras OCR.
            image = render_diagnosis(image, result, region_ids=True, word_boxes=False, hide_manual_underlines=True)
        else:
            image, _ = working_image(image)
        success, encoded = cv2.imencode(".jpg", image)
        if not success:
            abort(500)
        return Response(encoded.tobytes(), mimetype="image/jpeg")

    @app.post("/fotos/<int:job_id>/asignar")
    def assign(job_id):
        book_id = request.form.get("book_id", "")
        try:
            inbox.assign(job_id, book_id)
        except ValueError as exc:
            return render_job(inbox.get_job(job_id), error=str(exc), status=409)
        name = next(book["title"] for book in inbox.books() if book["id"] == book_id)
        flash(f"Fotografía asignada a «{name}».")
        return redirect(url_for("job_page", job_id=job_id), code=303)

    @app.post("/fotos/<int:job_id>/reintentar")
    def retry(job_id):
        inbox.retry(job_id)
        return redirect(url_for("job_page", job_id=job_id), code=303)

    def preview_passage(job_id, *, underline):
        job = inbox.get_job(job_id)
        if job["status"] != "review":
            return {"error": "Espera a que termine el OCR antes de añadir una cita."}, 409
        first = request.args.get("first_word", type=int)
        last = request.args.get("last_word", type=int)
        result = PageResult.from_dict(job["result"])
        try:
            words, text = prepare_passage(result.words, first, last, underline=underline)
        except ValueError as error:
            return {"error": str(error)}, 400
        return {"text": text, "words": [word.id for word in words]}

    @app.get("/fotos/<int:job_id>/corchetes/vista")
    def preview_bracket(job_id):
        return preview_passage(job_id, underline=False)

    @app.get("/fotos/<int:job_id>/subrayado/vista")
    def preview_underline(job_id):
        return preview_passage(job_id, underline=True)

    @app.post("/fotos/<int:job_id>/corchetes")
    def add_bracket(job_id):
        first = request.form.get("first_word", type=int)
        last = request.form.get("last_word", type=int)
        if first is None or last is None:
            raise ValueError("Elige la primera y la última palabra entre los corchetes.")
        inbox.add_bracket(job_id, first, last)
        flash("Cita entre corchetes añadida para revisar.")
        return redirect(url_for("job_page", job_id=job_id, _anchor=f"bracket-{first}-{last}",
                                **notes_origin(inbox.get_job(job_id))), code=303)

    @app.post("/fotos/<int:job_id>/subrayado")
    def add_underline(job_id):
        first = request.form.get("first_word", type=int)
        last = request.form.get("last_word", type=int)
        if first is None or last is None:
            raise ValueError("Elige el inicio y el final del subrayado.")
        region_id = inbox.add_underline(job_id, first, last)
        flash("Subrayado añadido para revisar.")
        return redirect(url_for("job_page", job_id=job_id, _anchor=region_id,
                                **notes_origin(inbox.get_job(job_id))), code=303)

    @app.post("/fotos/<int:job_id>/revision")
    def save_review(job_id):
        job = inbox.get_job(job_id)
        if job["status"] != "review":
            raise ValueError("El OCR todavía no está listo.")
        decisions = {}
        for index, region in enumerate(job["result"]["regions"]):
            decisions[region["id"]] = {
                "state": request.form.get(f"state_{index}", ""),
                "text": request.form.get(f"text_{index}", "").strip(),
                "comment": request.form.get(f"comment_{index}", "").strip(),
            }
        try:
            revision = int(request.form["revision"])
        except (KeyError, ValueError):
            raise ValueError("La revisión cambió. Abre la fotografía y vuelve a intentarlo.") from None
        value = request.form.get("page_number", "")
        attempted = {"revision": revision, "page_number": value, "decisions": decisions}
        try:
            page_number = int(value) if value else None
        except ValueError:
            return render_job(job, draft=attempted, error="Introduce un número de página válido.", status=400)
        try:
            review.save(job_id, revision, page_number, decisions)
        except ValueError as exc:
            status = 409 if isinstance(exc, ReviewConflict) else 400
            return render_job(job, draft=attempted, error=str(exc), status=status)
        flash("Revisión guardada.")
        if request.form.get("continue") == "next":
            _, active = book_context()
            if next_id := next_review(job, active):
                return redirect(url_for("job_page", job_id=next_id), code=303)
            return redirect(url_for("index"), code=303)
        origin = notes_origin(job)
        return redirect(url_for("job_page", job_id=job_id, _anchor=origin.get("cita"), **origin), code=303)

    @app.post("/libros/<book_id>/album")
    def album(book_id):
        if not allow_album or vault is None:
            abort(404)
        from .album import export_album

        books, _ = book_context()
        book = books[book_id]
        cover_id = request.form.get("cover_id", type=int)
        jobs = [job for job in inbox.jobs() if job["book_id"] == book_id]
        cover = next((job for job in jobs if job["id"] == cover_id), None)
        if cover is None or len(jobs) < 2:
            raise ValueError("Elige una portada y asigna al libro al menos una foto interior.")

        def photos():
            for job in [cover, *(job for job in jobs if job["id"] != cover_id)]:
                suffix = ".png" if Path(job["name"]).suffix.lower() == ".png" else ".jpg"
                yield suffix, inbox.read_original(job)

        try:
            path = export_album(vault, book_id, book["title"], book["author"], photos())
        except OSError:
            app.logger.exception("No se pudo preparar el álbum.")
            raise ValueError("No se pudo preparar el álbum. Comprueba la bóveda.") from None
        flash(f"Álbum preparado en {path.parent.name}/{path.name}")
        return redirect(url_for("index"), code=303)

    @app.post("/libros/<book_id>/<any(exportar,destilar):action>")
    def export(book_id, action):
        try:
            path = review.export(book_id, distill=action == "destilar")
        except OSError:
            app.logger.exception("No se pudo escribir la nota de MarginOCR.")
            message = "No se pudo escribir en la bóveda configurada. Consulta la ruta y vuelve a exportar."
            return render_template("marginocr.html", view="error", message=message), 409
        flash(f"Guardado en {path.parent.name}/{path.name}")
        return redirect(url_for("index"), code=303)

    return app
