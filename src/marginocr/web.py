"""Interfaz móvil local. Las fotos y las revisiones requieren sesión."""

from __future__ import annotations

import secrets
import tempfile
from pathlib import Path

import cv2
from flask import Flask, Request, Response, abort, flash, redirect, render_template, request, send_from_directory
from flask import session, url_for

from .contract import PageResult
from .deskew import rotate_bound
from .diagnose import render_diagnosis
from .inbox import Inbox
from .io import decode_bgr
from .preprocess import working_image
from .review import Review, ReviewConflict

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
               secret_key: bytes | None = None) -> Flask:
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

    def queue_context(books, active):
        counts = review.reviewed_counts()
        photos = []
        for job in reversed(inbox.jobs()):
            label, pending = _review_status(job, counts.get(job["id"], 0))
            photos.append({"job": job, "label": label, "pending": pending})
        if active:
            photos.sort(key=lambda photo: photo["job"]["book_id"] not in (active["id"], None))
        return {"photos": photos, "books": books, "rejections": inbox.rejections()[:15]}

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

    @app.get("/recursos/<any(marginocr.css,marginocr.js):name>")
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
            allow_upload=allow_upload, has_vault=vault is not None,
            **queue_context(books, active),
        )

    @app.get("/bandeja/fotos")
    def photo_list():
        return render_template("photos.html", **queue_context(*book_context()))

    @app.post("/libros")
    def add_book():
        title = request.form.get("title", "").strip()
        author = request.form.get("author", "").strip()
        if not title or len(title) > 180 or len(author) > 180:
            raise ValueError("Introduce un título y un autor de hasta 180 caracteres.")
        inbox.select_book(inbox.add_book(title, author))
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

    def render_job(job, *, draft=None, error=None, status=200):
        books, active = book_context()
        saved = review.get(job["id"])
        done = sum(entry["state"] in {"approved", "rejected"} for entry in saved["decisions"].values())
        label, _ = _review_status(job, done)
        next_id = next_review(job, active) if job["status"] == "review" else None
        return render_template("marginocr.html", view="job", job=job, books=books, active=active,
                               saved=draft if draft is not None else saved, label=label,
                               next_id=next_id, error=error, status=status), status

    @app.get("/fotos/<int:job_id>/imagen")
    def preview(job_id):
        job = inbox.get_job(job_id)
        try:
            image = decode_bgr(inbox.read_original(job))
        except OSError:
            return Response("El original no está disponible.", status=409, mimetype="text/plain")
        image, _ = working_image(image)
        if job["status"] == "review":
            result = PageResult.from_dict(job["result"])
            if result.transform:
                image = rotate_bound(image, result.transform.deskew_angle_deg)
            image = render_diagnosis(image, result, region_ids=True)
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
        return redirect(url_for("job_page", job_id=job_id), code=303)

    @app.post("/libros/<book_id>/<any(exportar,destilar):action>")
    def export(book_id, action):
        try:
            path = review.export(book_id, distill=action == "destilar")
        except OSError:
            message = "No se pudo escribir en la bóveda configurada. Consulta la ruta y vuelve a exportar."
            return render_template("marginocr.html", view="error", message=message), 409
        flash(f"Guardado en {path.parent.name}/{path.name}")
        return redirect(url_for("index"), code=303)

    return app
