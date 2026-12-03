"""Revisión humana persistente y exportación explícita al flujo CODE."""

from __future__ import annotations

import fcntl
import json
import os
import re
import sqlite3
import stat
import uuid
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote

from .contract import PageResult
from .export_md import END, START, quote_id, render_quote, slugify
from .inbox import Inbox

ORDER = "02 Ordenar"
DISTILL = "03 Destilar/Libros por destilar"


class ReviewConflict(ValueError):
    """El formulario corresponde a una versión anterior de la revisión."""


def _literal(value: str) -> str:
    value = " ".join(value.splitlines())
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\`*_\[\]~|!$])", r"\\\1", value)


@contextmanager
def _vault_directory(vault: Path, relative: str):
    # Resolve each component through an open directory, never through a symlink.
    vault = vault.expanduser().absolute()
    if ".." in vault.parts:
        raise ValueError("Usa una ruta absoluta de bóveda sin '..'.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(vault.anchor, flags)
    try:
        for part in vault.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        for part in Path(relative).parts:
            try:
                os.mkdir(part, mode=0o700, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def _write_note(directory: int, name: str, transform) -> None:
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        previous = None
        original = None
        mode = 0o600
    else:
        with os.fdopen(fd, "rb") as handle:
            original = os.fstat(handle.fileno())
            limit = 16 * 1024 * 1024
            if not stat.S_ISREG(original.st_mode) or original.st_size > limit:
                raise ValueError("El destino debe ser una nota Markdown regular de hasta 16 MiB.")
            raw = handle.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("La nota supera el límite de 16 MiB.")
            previous = raw.decode("utf-8")
            mode = original.st_mode & 0o666
    content = transform(previous)
    if content == previous:
        return
    temp_name = f".marginocr-{uuid.uuid4().hex}.tmp"
    temp_fd = os.open(
        temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=directory
    )
    try:
        with os.fdopen(temp_fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if original is None:
            os.link(temp_name, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        else:
            latest = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if not os.path.samestat(latest, original) or latest.st_ctime_ns != original.st_ctime_ns:
                raise ReviewConflict("La nota cambió durante la exportación. Vuelve a exportar.")
            os.replace(temp_name, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temp_name, dir_fd=directory)
        except FileNotFoundError:
            pass


def _merge_section(existing: str | None, header: str, block: str) -> str:
    if existing is None:
        return header + block
    if START not in existing and END not in existing:
        return existing.rstrip() + "\n\n" + block
    if existing.count(START) != 1 or existing.count(END) != 1 or existing.index(START) > existing.index(END):
        raise ValueError("Los delimitadores de la sección MarginOCR están dañados.")
    start = existing.index(START)
    end = existing.index(END) + len(END)
    return existing[:start] + block.rstrip("\n") + existing[end:]


class Review:
    def __init__(self, inbox: Inbox, vault: Path | None = None):
        self.inbox = inbox
        self.vault = vault
        self.db = inbox.root / "review.sqlite3"
        with closing(self._connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                """CREATE TABLE IF NOT EXISTS reviews (
                    job_id INTEGER PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    page_number INTEGER,
                    decisions TEXT NOT NULL
                )"""
            )

    def _connect(self):
        db = sqlite3.connect(self.db, timeout=15, isolation_level=None)
        db.execute("PRAGMA synchronous=FULL")
        return db

    @staticmethod
    def _read(db, job_id: int) -> dict:
        row = db.execute(
            "SELECT revision, page_number, decisions FROM reviews WHERE job_id = ?", (job_id,)
        ).fetchone()
        if row is None:
            return {"revision": 0, "page_number": None, "decisions": {}}
        return {"revision": row[0], "page_number": row[1], "decisions": json.loads(row[2])}

    def get(self, job_id: int) -> dict:
        with closing(self._connect()) as db:
            return self._read(db, job_id)

    def reviewed_counts(self) -> dict[int, int]:
        with closing(self._connect()) as db:
            return {
                job_id: sum(entry["state"] in {"approved", "rejected"} for entry in json.loads(decisions).values())
                for job_id, decisions in db.execute("SELECT job_id, decisions FROM reviews")
            }

    def save(self, job_id: int, revision: int, page_number: int | None, decisions: dict) -> None:
        job = self.inbox.get_job(job_id)
        if job["status"] != "review":
            raise ValueError("El OCR todavía no está listo.")
        if page_number is not None and not 1 <= page_number <= 999999:
            raise ValueError("Introduce un número de página válido.")
        if set(decisions) != {region["id"] for region in job["result"]["regions"]}:
            raise ValueError("La revisión debe corresponder a las regiones detectadas.")
        for entry in decisions.values():
            if entry["state"] not in {"pending", "approved", "rejected"}:
                raise ValueError("Decisión de revisión inválida.")
            if len(entry["text"]) > 8000 or len(entry["comment"]) > 2000:
                raise ValueError("La cita o el comentario supera el límite.")
            if entry["state"] == "approved" and (not entry["text"].strip() or page_number is None):
                raise ValueError("Introduce texto y número de página para aprobar una cita.")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self._read(db, job_id)["revision"] != revision:
                raise ReviewConflict("La revisión cambió. Recarga la página antes de guardar.")
            db.execute(
                """INSERT INTO reviews (job_id, revision, page_number, decisions) VALUES (?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET revision = excluded.revision,
                page_number = excluded.page_number, decisions = excluded.decisions""",
                (job_id, revision + 1, page_number, json.dumps(decisions, ensure_ascii=False)),
            )

    def export(self, book_id: str, *, distill: bool = False) -> Path:
        if self.vault is None:
            raise ValueError("Inicia la interfaz con --vault para exportar.")
        book = next((book for book in self.inbox.books() if book["id"] == book_id), None)
        if book is None:
            raise KeyError(book_id)
        note_stem = f"{slugify(book['title'])[:72]}-{book_id}"
        if not re.fullmatch(r"[a-f0-9]{32}", book_id):
            raise ValueError("Identificador de libro inválido.")
        name = note_stem + ".md"
        title = _literal(book["title"])
        header = (
            "---\n"
            f"title: {json.dumps(book['title'], ensure_ascii=False)}\n"
            f"author: {json.dumps(book['author'], ensure_ascii=False)}\n"
            f"marginocr_book_id: {book_id}\n"
            "tags: [marginocr, citas]\n---\n\n"
            f"# {title}\n\n"
        )
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            quotes = self._approved_quotes(db, book_id)
            block = START + "\n\n" + "\n".join(quotes) + END + "\n"
            with _vault_directory(self.vault, ORDER) as directory:
                if not quotes:
                    try:
                        os.stat(name, dir_fd=directory, follow_symlinks=False)
                    except FileNotFoundError:
                        raise ValueError("Aprueba alguna cita antes de exportar.") from None
                    if distill:
                        raise ValueError("Aprueba alguna cita antes de enviar el libro a destilar.")
                _write_note(directory, name, lambda old: _merge_section(old, header, block))
            if distill:
                with _vault_directory(self.vault, DISTILL) as directory:
                    distill_name = note_stem + "-destilar.md"
                    target = quote(f"../../{ORDER}/{name}")
                    link = f"{START}\n\n[Ver citas revisadas]({target})\n\n{END}\n"
                    _write_note(directory, distill_name, lambda old: _merge_section(old, f"# {title}\n\n", link))
                return self.vault / DISTILL / distill_name
        return self.vault / ORDER / name

    def _approved_quotes(self, db, book_id: str) -> list[str]:
        quotes = []
        seen = set()
        for job in self.inbox.jobs():
            if job["book_id"] != book_id or job["status"] != "review":
                continue
            review = self._read(db, job["id"])
            page = PageResult.from_dict(job["result"])
            page.page_number = review["page_number"]
            for region in page.regions:
                decision = review["decisions"].get(region.id)
                if not decision or decision["state"] != "approved":
                    continue
                text = _literal(decision["text"])
                identity = quote_id(page.page_number, text)
                if identity in seen:
                    continue
                seen.add(identity)
                quote = render_quote(page, replace(region, text=text, confirmed=True), None)
                if decision["comment"]:
                    quote += f"\n- Comentario: {_literal(decision['comment'])}\n"
                quotes.append(quote.rstrip() + "\n\n")
        return quotes
