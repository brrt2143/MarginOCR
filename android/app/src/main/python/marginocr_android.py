"""Android embedding entry points. Keep business logic in marginocr."""

from functools import partial
import json
import logging
import os
from pathlib import Path
import secrets
from threading import Event, Thread
from time import sleep

import cv2
from waitress import create_server

from marginocr.inbox import Inbox
from marginocr.ocr import ocr_words
from marginocr.pipeline import process_page
from marginocr.review import Review
from marginocr.review import merge_generated_note as merge_export
from marginocr.web import create_app

logger = logging.getLogger(__name__)

_inbox = None
_worker_notice = "Iniciando el OCR local."
_wakeup = Event()
_endpoint = None


def _read_words(engine, rgb, lang):
    success, png = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
    if not success:
        raise ValueError("No se pudo preparar la imagen para Tesseract.")
    return json.loads(engine.readWords(png.tobytes(), lang))


def _process(inbox):
    global _worker_notice
    while True:
        try:
            with inbox.worker():
                _worker_notice = None
                while True:
                    inbox.scan()
                    if inbox.process_next():
                        continue
                    _wakeup.wait(timeout=0.75)
                    _wakeup.clear()
        except Exception:
            _worker_notice = "El OCR se interrumpió. La cola se conserva y se reintentará automáticamente."
            logger.exception("El trabajador de OCR se detuvo; se reiniciará.")
            sleep(3)


def start(files_directory, engine):
    global _inbox, _endpoint
    if _endpoint is not None:
        return _endpoint

    root = Path(files_directory)
    os.environ["MARGINOCR_ANDROID_FILES_DIR"] = str(root)
    vault = root / "exportacion"
    vault.mkdir(parents=True, exist_ok=True)
    recognizer = partial(ocr_words, data_reader=partial(_read_words, engine))
    inbox = Inbox(root / "marginocr", settle_seconds=0, processor=partial(process_page, recognizer=recognizer))
    token = secrets.token_urlsafe(24)
    app = create_app(
        inbox, token=token, vault=vault, allow_upload=False, allow_album=True,
        worker_notice=lambda: _worker_notice,
    )
    server = create_server(
        app, host="127.0.0.1", port=0, threads=4,
        max_request_body_size=app.config["MAX_CONTENT_LENGTH"],
    )
    Thread(target=_process, args=(inbox,), daemon=True, name="marginocr-ocr").start()
    Thread(target=server.run, daemon=True, name="marginocr-http").start()
    _inbox = inbox
    _endpoint = json.dumps({"url": f"http://127.0.0.1:{server.effective_port}/", "code": token})
    return _endpoint


def receive(path, filename):
    if _inbox is None:
        raise RuntimeError("MarginOCR todavía está iniciando.")
    with Path(path).open("rb") as source:
        _inbox.receive_upload(source, filename, None)
    _wakeup.set()


def book_markdown(book_id, filename_only=False, include_page=True, include_comments=True):
    if _inbox is None:
        raise RuntimeError("MarginOCR todavía está iniciando.")
    review = Review(_inbox)
    if include_page and include_comments:
        filename, markdown = review.book_markdown(book_id)
    else:
        filename, markdown = review.book_markdown(
            book_id, include_page=include_page, include_comments=include_comments,
        )
    return filename if filename_only else markdown
