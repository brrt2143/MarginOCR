"""Bandeja local y cola OCR persistente para Linux.

La raíz de la bandeja queda sin asignar. Cada subcarpeta de libro liga las
fotos a un ID fijo. Los productores publican el nombre final al terminar
de escribir. El sondeo aporta una segunda comprobación.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import fcntl
import hashlib
import io
import json
import logging
import math
import os
import re
import sqlite3
import stat
import sys
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

__all__ = ["Inbox"]

_SCHEMA_VERSION = 3
_LOG = logging.getLogger(__name__)
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_RENAME_NOREPLACE = 1
_BUSY_TIMEOUT_MS = 5000
_READ_BLOCK = 1 << 20
_MAX_PIXELS = 48_000_000
_PARTIAL_SUFFIXES = (
    ".part",
    ".partial",
    ".tmp",
    ".temp",
    ".crdownload",
    ".download",
    ".swp",
)
_IMAGE_EXTENSIONS = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png"}
_JPEG_MAGIC = b"\xff\xd8\xff"
_JPEG_EOI = b"\xff\xd9"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_PNG_IEND = b"\x00\x00\x00\x00IEND\xaeB`\x82"

_JOB_FIELDS = (
    "id",
    "name",
    "sha256",
    "book_id",
    "status",
    "error",
    "original_path",
    "result",
    "attempts",
    "created_at",
    "updated_at",
)
_BOOK_FIELDS = (
    "id", "title", "author", "language", "created_at", "edition", "isbn", "tags", "original_title",
)
_REJECTION_FIELDS = (
    "relpath",
    "name",
    "sha256",
    "size",
    "reason",
    "detail",
    "count",
    "first_seen",
    "last_seen",
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS books (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'spa+eng',
    created_at TEXT NOT NULL,
    edition TEXT NOT NULL DEFAULT '',
    isbn TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    original_title TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sha256 TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    book_id TEXT REFERENCES books(id),
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'review', 'error')),
    error TEXT,
    original_path TEXT NOT NULL,
    result TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, id);
CREATE INDEX IF NOT EXISTS idx_jobs_book ON jobs(book_id);

CREATE TABLE IF NOT EXISTS sources (
    relpath TEXT PRIMARY KEY,
    dev INTEGER NOT NULL,
    ino INTEGER NOT NULL,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    ctime_ns INTEGER,
    sha256 TEXT NOT NULL,
    job_id INTEGER
);

CREATE TABLE IF NOT EXISTS rejections (
    relpath TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    dev INTEGER,
    ino INTEGER,
    size INTEGER,
    mtime_ns INTEGER,
    ctime_ns INTEGER,
    sha256 TEXT,
    reason TEXT NOT NULL,
    detail TEXT,
    count INTEGER NOT NULL DEFAULT 1,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _book_text(value: str, field: str, limit: int) -> str:
    text = str(value or "")
    if text and text.splitlines() != [text]:
        raise ValueError(f"No se permiten saltos de línea en {field}.")
    text = text.strip()
    if len(text) > limit:
        raise ValueError(f"Introduce como máximo {limit} caracteres en {field}.")
    return text


def _book_isbn(value: str) -> str:
    text = _book_text(value, "el ISBN", 32)
    isbn = re.sub(r"[\s\-‐‑]", "", text).upper()
    if not text:
        return ""
    if re.fullmatch(r"[0-9]{9}[0-9X]", isbn):
        digits = [10 if digit == "X" else int(digit) for digit in isbn]
        if sum(index * digit for index, digit in enumerate(digits, 1)) % 11 == 0:
            return isbn
    elif re.fullmatch(r"97[89][0-9]{10}", isbn):
        if sum(int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(isbn)) % 10 == 0:
            return isbn
    raise ValueError("Introduce un ISBN válido de 10 o 13 caracteres.")


def _book_tags(value: str) -> list[str]:
    raw = str(value or "")
    if len(raw) > 1000:
        raise ValueError("Las etiquetas pueden ocupar hasta 1000 caracteres en total.")
    labels = {}
    for item in _book_text(raw, "las etiquetas", 1000).split(","):
        label = _book_text(item, "cada etiqueta", 48)
        if label:
            labels.setdefault(unicodedata.normalize("NFC", label).casefold(), label)
    if len(labels) > 20:
        raise ValueError("Introduce como máximo 20 etiquetas.")
    return list(labels.values())


def _book_metadata(title: str, author: str, edition: str, isbn: str, tags: str) -> tuple[str, ...]:
    title = _book_text(title, "el título", 180)
    if not title:
        raise ValueError("Introduce el título del libro.")
    return (
        title, _book_text(author, "el autor", 180), _book_text(edition, "la edición", 180),
        _book_isbn(isbn), json.dumps(_book_tags(tags), ensure_ascii=False),
    )


class _TooLarge(Exception):
    """El archivo supera max_bytes durante la lectura acotada."""


class _Candidate(NamedTuple):
    """Archivo candidato dentro de inbox/, con su fd de directorio y stat."""

    relpath: str
    name: str
    book_id: str | None
    dir_fd: int
    root_fd: int
    st: os.stat_result


def _default_root() -> Path:
    return Path.home() / ".local" / "share" / "marginocr"


def _reject_checkout_location(path: Path) -> None:
    """Rechaza rutas dentro de un checkout git (ancestro .git), sin crear nada."""
    if any(os.path.lexists(parent / ".git") for parent in (path, *path.parents)):
        raise ValueError("El estado y las fotos deben quedar fuera de un repositorio Git.")


@contextlib.contextmanager
def _directory(path: Path, *, create: bool = False, private: bool = False):
    anchor = Path(path.anchor)
    if hasattr(sys, "getandroidapilevel"):
        # El sandbox de Android permite abrir el directorio privado de la app.
        # Sus ancestros solo permiten atravesar la ruta.
        anchor = Path(os.environ["MARGINOCR_ANDROID_FILES_DIR"])
    parts = path.relative_to(anchor).parts
    if ".." in parts:
        raise ValueError("La ruta sale del directorio de almacenamiento.")
    fd = os.open(anchor, _DIRECTORY_FLAGS)
    try:
        for part in parts:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, _DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        if private:
            if os.fstat(fd).st_uid != os.getuid():
                raise ValueError("La carpeta de estado debe pertenecer al usuario actual.")
            os.fchmod(fd, 0o700)
        yield fd
    finally:
        os.close(fd)


def _is_under(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextlib.contextmanager
def _temporary(directory: int, data: bytes):
    name = f".marginocr-{uuid.uuid4().hex}.tmp"
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        yield name
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name, dir_fd=directory)


def _rename_exclusive(directory: int, source: str, target: str) -> None:
    # Linux renameat2 publishes a complete file and fails if the name exists.
    try:
        renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError:
        raise OSError("La publicación necesita renameat2 en Linux.") from None
    renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    if renameat2(directory, os.fsencode(source), directory, os.fsencode(target), _RENAME_NOREPLACE):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def _publish_new_file(directory: int, source: str, target: str) -> None:
    if hasattr(sys, "getandroidapilevel"):
        _rename_exclusive(directory, source, target)
    else:
        os.link(source, target, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)


def _stat_quiet(name: str, dir_fd: int) -> os.stat_result | None:
    try:
        return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except OSError:
        return None


def _sig(st: os.stat_result) -> tuple[int, int, int, int, int]:
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _ident(st: os.stat_result | None) -> tuple:
    return _sig(st) if st is not None else (None,) * 5


def _is_partial_name(name: str) -> bool:
    return name.startswith(".") or name.lower().endswith(_PARTIAL_SUFFIXES)


def _extension_kind(name: str) -> str | None:
    return _IMAGE_EXTENSIONS.get(Path(name).suffix.lower())


def _sanitize_detail(exc: BaseException) -> str:
    """Detalle de una línea, acotado; sin bytes ni rutas del sistema."""
    text = " ".join(str(exc).split()) or exc.__class__.__name__
    return text[:400]


def _validate_image(data: bytes, kind: str | None) -> tuple[str, str | None] | None:
    """Valida bytes como imagen real del tipo anunciado; None si es válida."""
    if not data:
        return ("empty_file", None)
    if kind == "jpeg":
        if not data.startswith(_JPEG_MAGIC):
            return ("content_mismatch", "extensión JPEG con contenido no JPEG")
        if not data.endswith(_JPEG_EOI):
            return ("truncated", "JPEG sin marcador EOI final")
    elif kind == "png":
        if not data.startswith(_PNG_MAGIC):
            return ("content_mismatch", "extensión PNG con contenido no PNG")
        if not data.endswith(_PNG_IEND):
            return ("truncated", "PNG sin IEND final")
    else:
        return ("unsupported_extension", None)
    try:
        from PIL import Image  # perezoso: Pillow solo al validar contenido
    except Exception as exc:  # pragma: no cover
        return ("decode_unavailable", _sanitize_detail(exc))
    try:
        with Image.open(io.BytesIO(data)) as probe:
            width, height = probe.size
            if width * height > _MAX_PIXELS:
                return ("too_many_pixels", f"{width}x{height} supera {_MAX_PIXELS} píxeles")
            probe.verify()
        with Image.open(io.BytesIO(data)) as image:
            image.load()
    except Exception as exc:
        return ("decode_failed", _sanitize_detail(exc))
    return None


def _safe_upload_name(filename: str) -> str:
    """Acepta solo un nombre base seguro; nada de rutas ni traversal."""
    raw = str(filename)
    name = os.path.basename(raw)
    if name != raw or not name or "\\" in name or any(ord(char) < 32 for char in name):
        raise ValueError("filename debe ser un nombre base sin rutas")
    if name.startswith(".") or _is_partial_name(name):
        raise ValueError("filename oculto o parcial no permitido")
    if len(name.encode("utf-8")) > 255:
        raise ValueError("filename demasiado largo")
    return name


def _read_bounded(stream: Any, max_bytes: int) -> bytes:
    """Lee un stream binario con tope estricto de tamaño."""
    chunks: list[bytes] = []
    total = 0
    while True:
        block = stream.read(_READ_BLOCK)
        if not block:
            break
        if isinstance(block, str):
            raise ValueError("stream binario requerido")
        total += len(block)
        if total > max_bytes:
            raise ValueError(f"too_large: supera {max_bytes} bytes")
        chunks.append(block)
    return b"".join(chunks)


def validate_photo(name: str, data: bytes) -> str:
    """Comprueba nombre base y contenido de una foto que ya se leyó con límite."""
    name = _safe_upload_name(name)
    kind = _extension_kind(name)
    if kind is None:
        raise ValueError("unsupported_extension: se requiere .jpg, .jpeg o .png")
    failure = _validate_image(data, kind)
    if failure is not None:
        reason, detail = failure
        raise ValueError(f"{reason}: {detail or 'contenido no válido'}")
    return kind


@contextlib.contextmanager
def _txn(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Transacción de escritura corta BEGIN IMMEDIATE."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _job_dict(row: tuple) -> dict:
    job = dict(zip(_JOB_FIELDS, row))
    job["result"] = json.loads(job["result"]) if job["result"] else None
    return job


class Inbox:
    """Bandeja + cola + worker (contrato de datos 1.0).

    Args:
        root: raíz de estado fuera de Git, por defecto ``~/.local/share/marginocr``.
        inbox_dir: bandeja a vigilar; por defecto ``root/inbox``. Los receptores
            deben publicar en ella archivos completos.
        settle_seconds: ventana estable antes de aceptar un archivo.
        max_bytes: tope de tamaño por foto (25 MiB por defecto).
        processor: callable ``processor(path, *, lang=str) -> PageResult``;
            por defecto ``pipeline.process_page``, importado perezosamente
            para no cargar OpenCV/Tesseract al instanciar la bandeja.

    Job expuesto: ``id`` (int), ``name`` (nombre original), ``sha256``,
    ``book_id``, ``status`` (queued/running/review/error), ``error``,
    ``original_path`` (absoluta, copia privada por digest), ``result``
    (dict ``contract.PageResult`` 1.0 o None), ``attempts``.

    Excepciones: ``ValueError`` (argumentos o contenido inválido),
    ``KeyError`` (libro o job inexistente), ``RuntimeError`` (worker ya
    activo, inconsistencia de almacenamiento) y ``OSError`` (E/S, se
    propaga). Todo el acceso web es por ids.
    """

    def __init__(
        self,
        root: Path | None = None,
        *,
        inbox_dir: Path | None = None,
        settle_seconds: float = 3.0,
        max_bytes: int = 25 * 1024 * 1024,
        processor: Callable[..., Any] | None = None,
    ) -> None:
        if not math.isfinite(settle_seconds) or settle_seconds < 0:
            raise ValueError("settle_seconds debe ser finito y no negativo")
        if max_bytes <= 0:
            raise ValueError("max_bytes debe ser positivo")
        resolved_root = Path(root).expanduser() if root is not None else _default_root()
        self.root = Path(os.path.abspath(resolved_root))
        _reject_checkout_location(self.root)
        if self.root in {Path(self.root.anchor), Path.home()}:
            raise ValueError("Elige una carpeta de estado dedicada.")
        resolved_inbox = (
            Path(inbox_dir).expanduser() if inbox_dir is not None else self.root / "inbox"
        )
        self._inbox_dir = Path(os.path.abspath(resolved_inbox))
        _reject_checkout_location(self._inbox_dir)
        self.settle_seconds = float(settle_seconds)
        self.max_bytes = int(max_bytes)
        self._originals_dir = self.root / "originals"
        self._db_path = self.root / "inbox.sqlite3"
        self._lock_path = self.root / "worker.lock"
        self._processor = processor
        self._op_lock = threading.RLock()
        self._stable: dict[str, tuple[tuple[int, int, int, int, int], float]] = {}
        if _is_under(self._originals_dir, self._inbox_dir) or _is_under(
            self._inbox_dir, self._originals_dir
        ):
            raise ValueError("inbox_dir no puede solaparse con el almacén originals/")
        self._ensure_layout()

    # -- propiedades fijas -------------------------------------------------

    @property
    def directory(self) -> Path:
        """Ruta de la bandeja vigilada (inbox)."""
        return self._inbox_dir

    # -- infraestructura ---------------------------------------------------

    def _ensure_layout(self) -> None:
        with _directory(self.root, create=True, private=True) as directory:
            for name in ("inbox.sqlite3", "inbox.sqlite3-wal", "inbox.sqlite3-shm",
                         "review.sqlite3", "review.sqlite3-wal", "review.sqlite3-shm", "worker.lock"):
                info = _stat_quiet(name, directory)
                if info and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                    raise ValueError("El estado debe almacenarse en archivos regulares privados.")
        with _directory(self._originals_dir, create=True, private=True), _directory(
            self._inbox_dir, create=True, private=_is_under(self._inbox_dir, self.root)
        ):
            pass
        self._init_db()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA_SQL)
            with _txn(conn):
                for table in ("sources", "rejections"):
                    if not any(row[1] == "ctime_ns" for row in conn.execute(f"PRAGMA table_info({table})")):
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN ctime_ns INTEGER")
                book_columns = {row[1] for row in conn.execute("PRAGMA table_info(books)")}
                for column, default in (("edition", "''"), ("isbn", "''"), ("tags", "'[]'"), ("original_title", "''")):
                    if column not in book_columns:
                        conn.execute(f"ALTER TABLE books ADD COLUMN {column} TEXT NOT NULL DEFAULT {default}")
                conn.execute("UPDATE books SET original_title = title WHERE original_title = ''")
                conn.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Conexión SQLite por operación, con busy_timeout y foreign_keys."""
        conn = sqlite3.connect(
            self._db_path, timeout=_BUSY_TIMEOUT_MS / 1000.0, isolation_level=None
        )
        try:
            conn.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=FULL")
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _book_ids(conn: sqlite3.Connection) -> list[str]:
        return [row[0] for row in conn.execute("SELECT id FROM books ORDER BY id")]

    # -- libros ------------------------------------------------------------

    def add_book(
        self, title: str, author: str = "", language: str = "spa+eng", *,
        edition: str = "", isbn: str = "", tags: str = "",
    ) -> str:
        """Crea el libro, su directorio fijo inbox/<id>/ y devuelve el id hex."""
        title, author, edition, isbn, encoded_tags = _book_metadata(title, author, edition, isbn, tags)
        language = str(language or "spa+eng").strip() or "spa+eng"
        book_id = uuid.uuid4().hex
        with self._op_lock, _directory(self._inbox_dir) as directory:
            os.mkdir(book_id, mode=0o700, dir_fd=directory)
            os.fsync(directory)
            with self._connect() as conn, _txn(conn):
                conn.execute(
                    "INSERT INTO books (id, title, author, language, created_at, edition, isbn, tags, original_title)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (book_id, title, author, language, _now_iso(), edition, isbn, encoded_tags, title),
                )
        return book_id

    def update_book(
        self, book_id: str, title: str, author: str = "", *,
        edition: str = "", isbn: str = "", tags: str = "",
    ) -> None:
        """Guarda la ficha editorial sin alterar el ID ni el título original."""
        metadata = _book_metadata(title, author, edition, isbn, tags)
        with self._op_lock, self._connect() as conn, _txn(conn):
            result = conn.execute(
                "UPDATE books SET title = ?, author = ?, edition = ?, isbn = ?, tags = ? WHERE id = ?",
                (*metadata, book_id),
            )
            if not result.rowcount:
                raise KeyError(book_id)

    def books(self) -> list[dict]:
        """Devuelve las fichas por orden de alta con sus etiquetas como listas."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, author, language, created_at, edition, isbn, tags, original_title"
                " FROM books ORDER BY created_at, id"
            ).fetchall()
        books = [dict(zip(_BOOK_FIELDS, row)) for row in rows]
        for book in books:
            book["tags"] = json.loads(book["tags"])
        return books

    def active_book(self) -> str | None:
        """Libro activo (solo preferencia de UI) o None."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = 'active_book'"
            ).fetchone()
        return row[0] if row else None

    def select_book(self, book_id: str | None) -> None:
        """Fija el libro activo de la UI; None lo limpia. No toca jobs."""
        with self._op_lock:
            if book_id is not None:
                with self._connect() as conn:
                    exists = conn.execute(
                        "SELECT 1 FROM books WHERE id = ?", (book_id,)
                    ).fetchone()
                if exists is None:
                    raise KeyError(book_id)
            with self._connect() as conn, _txn(conn):
                if book_id is None:
                    conn.execute("DELETE FROM settings WHERE key = 'active_book'")
                else:
                    conn.execute(
                        "INSERT INTO settings (key, value) VALUES ('active_book', ?)"
                        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (book_id,),
                    )

    # -- vigilancia --------------------------------------------------------

    def scan(self) -> None:
        """Revisa archivos estables y conserva candidatos para el siguiente sondeo."""
        listed: set[str] = set()
        with self._op_lock, _directory(self._inbox_dir) as root_fd, self._connect() as conn:
            self._scan_directory(root_fd, root_fd, None, conn, listed)
            for book_id in self._book_ids(conn):
                if not re.fullmatch(r"[0-9a-f]{32}", book_id):
                    continue
                try:
                    book_fd = os.open(book_id, _DIRECTORY_FLAGS, dir_fd=root_fd)
                except OSError:
                    continue
                try:
                    self._scan_directory(root_fd, book_fd, book_id, conn, listed)
                finally:
                    os.close(book_fd)
            self._stable = {key: value for key, value in self._stable.items() if key in listed}

    def _scan_directory(self, root_fd, directory, book_id, conn, listed) -> None:
        now = time.monotonic()
        for name in sorted(os.listdir(directory)):
            cand = self._candidate(directory, root_fd, name, book_id, conn, listed)
            if cand is None:
                continue
            signature = _sig(cand.st)
            observed = self._stable.get(cand.relpath)
            if observed is None or observed[0] != signature:
                observed = self._stable[cand.relpath] = (signature, now)
            if now - observed[1] >= self.settle_seconds:
                try:
                    self._accept(cand)
                except OSError as exc:
                    _LOG.warning("No se pudo incorporar una fotografía (errno=%s).", exc.errno)

    def _candidate(
        self,
        dir_fd: int,
        root_fd: int,
        name: str,
        book_id: str | None,
        conn: sqlite3.Connection,
        listed: set[str],
    ) -> _Candidate | None:
        """Filtra un nombre de directorio a candidato válido (o lo rechaza)."""
        if name.startswith(".") or _is_partial_name(name):
            return None
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:
            return None  # nombre no representable: se ignora
        relpath = f"{book_id}/{name}" if book_id else name
        st = _stat_quiet(name, dir_fd)
        if st is None or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            return None  # symlink, directorio, fifo, socket o dispositivo
        listed.add(relpath)
        ident = _ident(st)
        already = conn.execute(
            "SELECT 1 FROM sources WHERE relpath = ? AND dev = ? AND ino = ?"
            " AND size = ? AND mtime_ns = ? AND ctime_ns = ?",
            (relpath, *ident),
        ).fetchone()
        if already:
            return None
        rejected = conn.execute(
            "SELECT 1 FROM rejections WHERE relpath = ? AND dev IS ? AND ino IS ?"
            " AND size IS ? AND mtime_ns IS ? AND ctime_ns IS ?",
            (relpath, *ident),
        ).fetchone()
        if rejected:
            return None  # rechazo persistente con identidad sin cambios
        if st.st_size > self.max_bytes:
            self._reject(
                relpath, name, st, "too_large", f"supera max_bytes={self.max_bytes}", None
            )
            return None
        if _extension_kind(name) is None:
            self._reject(relpath, name, st, "unsupported_extension", None, None)
            return None
        return _Candidate(relpath, name, book_id, dir_fd, root_fd, st)

    def _accept(self, cand: _Candidate) -> None:
        """Lee, valida y convierte un candidato estable en job (o rechazo)."""
        kind = _extension_kind(cand.name)
        try:
            payload = self._read_stable(cand)
        except _TooLarge:
            self._stable.pop(cand.relpath, None)
            self._reject(
                cand.relpath,
                cand.name,
                cand.st,
                "too_large",
                f"supera max_bytes={self.max_bytes}",
                None,
            )
            return
        if payload is None or not self._still_current(cand):
            self._stable.pop(cand.relpath, None)
            return
        data, digest = payload
        failure = _validate_image(data, kind)
        if not self._still_current(cand):
            self._stable.pop(cand.relpath, None)
            return
        if failure is not None:
            reason, detail = failure
            self._stable.pop(cand.relpath, None)
            self._reject(cand.relpath, cand.name, cand.st, reason, detail, digest)
            return
        try:
            self._commit_job(cand, data, digest)
        finally:
            self._stable.pop(cand.relpath, None)

    def _read_stable(self, cand: _Candidate) -> tuple[bytes, str] | None:
        """Lectura acotada con dir_fd, O_NOFOLLOW y comprobaciones fstat."""
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            fd = os.open(cand.name, flags, dir_fd=cand.dir_fd)
        except OSError:
            return None
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):
                return None
            if before.st_nlink != 1 or _sig(before) != _sig(cand.st):
                return None
            digest = hashlib.sha256()
            chunks: list[bytes] = []
            total = 0
            while True:
                block = os.read(fd, _READ_BLOCK)
                if not block:
                    break
                total += len(block)
                if total > self.max_bytes:
                    raise _TooLarge(total)
                chunks.append(block)
                digest.update(block)
            data = b"".join(chunks)
            after = os.fstat(fd)
        finally:
            os.close(fd)
        if _sig(before) != _sig(after) or len(data) != before.st_size:
            return None
        return data, digest.hexdigest()

    def _still_current(self, cand: _Candidate) -> bool:
        item = _stat_quiet(cand.name, cand.dir_fd)
        if item is None or _sig(item) != _sig(cand.st):
            return False
        try:
            with _directory(self._inbox_dir) as root_fd:
                if not os.path.samestat(os.fstat(root_fd), os.fstat(cand.root_fd)):
                    return False
                if cand.book_id is None:
                    return True
                book = _stat_quiet(cand.book_id, root_fd)
                return book is not None and os.path.samestat(book, os.fstat(cand.dir_fd))
        except OSError:
            return False

    def _commit_job(self, cand: _Candidate, data: bytes, digest: str) -> None:
        """Preserva el original y crea el job con dedup, en transacción corta."""
        extension = ".png" if _extension_kind(cand.name) == "png" else ".jpg"
        with self._connect() as conn:
            row = conn.execute("SELECT original_path FROM jobs WHERE sha256 = ?", (digest,)).fetchone()
        original_path = Path(row[0]) if row else self._store_original(data, digest, extension)
        if not self._still_current(cand):
            return
        now = _now_iso()
        st = cand.st
        with self._connect() as conn, _txn(conn):
            existing = conn.execute(
                "SELECT id, book_id FROM jobs WHERE sha256 = ?", (digest,)
            ).fetchone()
            if existing is None:
                cursor = conn.execute(
                    "INSERT INTO jobs (sha256, name, book_id, status, error,"
                    " original_path, result, attempts, created_at, updated_at)"
                    " VALUES (?, ?, ?, 'queued', NULL, ?, NULL, 0, ?, ?)",
                    (digest, cand.name, cand.book_id, str(original_path), now, now),
                )
                job_id = int(cursor.lastrowid or 0)
            else:
                job_id = int(existing[0])
            conn.execute(
                "INSERT INTO sources (relpath, dev, ino, size, mtime_ns, ctime_ns, sha256, job_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(relpath) DO UPDATE SET dev = excluded.dev,"
                " ino = excluded.ino, size = excluded.size,"
                " mtime_ns = excluded.mtime_ns, ctime_ns = excluded.ctime_ns, sha256 = excluded.sha256,"
                " job_id = excluded.job_id",
                (cand.relpath, *_sig(st), digest, job_id),
            )
            if existing is not None and cand.book_id is not None and cand.book_id != existing[1]:
                self._record_rejection(
                    conn, cand.relpath, cand.name, st, "duplicate_book",
                    f"Ya existe como fotografía #{job_id}. Conserva su primera asignación.", digest,
                )
            else:
                conn.execute("DELETE FROM rejections WHERE relpath = ?", (cand.relpath,))

    def _store_original(self, data: bytes, digest: str, extension: str) -> Path:
        name = digest + extension
        with _directory(self._originals_dir) as directory:
            with _temporary(directory, data) as temp:
                try:
                    _rename_exclusive(directory, temp, name)
                except FileExistsError:
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                    with os.fdopen(fd, "rb") as handle:
                        info = os.fstat(handle.fileno())
                        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != len(data):
                            raise OSError(errno.EINVAL, "El almacén contiene un original irregular.")
                        if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                            raise OSError(errno.EIO, "El original conservado no coincide con su SHA-256.")
            os.fsync(directory)
        return self._originals_dir / name

    # -- rechazos ----------------------------------------------------------

    def _reject(
        self,
        relpath: str,
        name: str,
        st: os.stat_result | None,
        reason: str,
        detail: str | None,
        sha256: str | None,
    ) -> None:
        """Marca persistente por identidad exacta; el archivo se conserva."""
        with self._connect() as conn, _txn(conn):
            self._record_rejection(conn, relpath, name, st, reason, detail, sha256)

    @staticmethod
    def _record_rejection(conn, relpath, name, st, reason, detail, sha256) -> None:
        now = _now_iso()
        conn.execute(
            "INSERT INTO rejections (relpath, name, dev, ino, size, mtime_ns, ctime_ns,"
            " sha256, reason, detail, count, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)"
            " ON CONFLICT(relpath) DO UPDATE SET name = excluded.name,"
            " dev = excluded.dev, ino = excluded.ino, size = excluded.size,"
            " mtime_ns = excluded.mtime_ns, ctime_ns = excluded.ctime_ns, sha256 = excluded.sha256,"
            " reason = excluded.reason, detail = excluded.detail,"
            " count = rejections.count + 1, last_seen = excluded.last_seen",
            (relpath, name, *_ident(st), sha256, reason, detail, now, now),
        )
        _LOG.warning("Fotografía rechazada (%s).", reason)

    def rejections(self) -> list[dict]:
        """Rechazos de validación persistentes, para la web (por ids/ruta relativa)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT relpath, name, sha256, size, reason, detail, count,"
                " first_seen, last_seen FROM rejections ORDER BY relpath"
            ).fetchall()
        return [dict(zip(_REJECTION_FIELDS, row)) for row in rows]

    def clear_rejections(self) -> None:
        """Limpia todas las marcas; los archivos se revalidan en el próximo scan."""
        with self._op_lock, self._connect() as conn, _txn(conn):
            conn.execute("DELETE FROM rejections")

    # -- cola y procesado --------------------------------------------------

    def jobs(self) -> list[dict]:
        """Todos los jobs, en orden de llegada (FIFO por id)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, name, sha256, book_id, status, error, original_path,"
                " result, attempts, created_at, updated_at FROM jobs ORDER BY id"
            ).fetchall()
        return [_job_dict(row) for row in rows]

    def reviewed_jobs(self, book_id: str | None = None) -> Iterator[dict]:
        """Lee una foto lista por vez. El filtro de libro se aplica antes de cargar el OCR."""
        query = (
            "SELECT id, name, sha256, book_id, status, error, original_path,"
            " result, attempts, created_at, updated_at FROM jobs WHERE status = 'review'"
        )
        parameters = ()
        if book_id is not None:
            query += " AND book_id = ?"
            parameters = (book_id,)
        with self._connect() as conn:
            for row in conn.execute(query + " ORDER BY id", parameters):
                yield _job_dict(row)

    def get_job(self, job_id: int) -> dict:
        """Un job por id; KeyError si no existe."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, name, sha256, book_id, status, error, original_path,"
                " result, attempts, created_at, updated_at FROM jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
        if row is None:
            raise KeyError(job_id)
        return _job_dict(row)

    def read_original(self, job: dict) -> bytes:
        """Lee el original privado y valida la identidad antes de usarlo."""
        digest = job["sha256"]
        path = Path(job["original_path"])
        if (not re.fullmatch(r"[0-9a-f]{64}", digest) or path.parent != self._originals_dir
                or path.name not in {digest, digest + ".jpg", digest + ".png"}):
            raise ValueError("La referencia al original es inválida.")
        with _directory(self._originals_dir) as directory:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
            fd = os.open(path.name, flags, dir_fd=directory)
            with os.fdopen(fd, "rb") as handle:
                before = os.fstat(handle.fileno())
                if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                    raise ValueError("El original debe ser un archivo privado regular.")
                data = _read_bounded(handle, self.max_bytes)
                if _sig(before) != _sig(os.fstat(handle.fileno())) or hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError("Los bytes del original cambiaron o su SHA-256 no coincide.")
        return data

    def process_next(self) -> bool:
        """Procesa el job 'queued' más antiguo; True si procesó alguno.

        Reclama en transacción corta ('running', attempts+1), ejecuta el
        procesador fuera de transacción y termina en 'review' (dict
        ``PageResult`` 1.0) o 'error' recuperable con ``.retry()``.
        """
        with self._op_lock:
            claimed = self._claim_next()
            if claimed is None:
                return False
            job_id, language, attempt = claimed
            try:
                result = self._run_processor(self.get_job(job_id), language)
                self._finish_review(job_id, attempt, result)
            except Exception as exc:
                self._finish_error(job_id, attempt, exc)
            return True

    def _claim_next(self) -> tuple[int, str, int] | None:
        with self._connect() as conn, _txn(conn):
            row = conn.execute(
                "SELECT j.id, COALESCE(b.language, 'spa+eng'), j.attempts + 1"
                " FROM jobs j LEFT JOIN books b ON b.id = j.book_id"
                " WHERE j.status = 'queued' ORDER BY j.id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE jobs SET status = 'running', attempts = attempts + 1,"
                " error = NULL, updated_at = ? WHERE id = ? AND status = 'queued'",
                (_now_iso(), row[0]),
            )
            return (int(row[0]), str(row[1]), int(row[2]))

    def _run_processor(self, job: dict, language: str) -> Any:
        data = self.read_original(job)
        image_path = job["original_path"]
        if self._processor is not None:
            return self._processor(image_path, lang=language)
        from .pipeline import process_page

        return process_page(image_path, lang=language, image_bytes=data)

    def _finish_review(self, job_id: int, attempt: int, result: Any) -> None:
        payload = result.to_dict() if hasattr(result, "to_dict") else dict(result)
        from .contract import PageResult  # contrato 1.0: normaliza y valida forma

        normalized = PageResult.from_dict(payload).to_dict()
        with self._connect() as conn, _txn(conn):
            conn.execute(
                "UPDATE jobs SET status = 'review', result = ?, error = NULL,"
                " updated_at = ? WHERE id = ? AND status = 'running' AND attempts = ?",
                (json.dumps(normalized, ensure_ascii=False), _now_iso(), job_id, attempt),
            )

    def _finish_error(self, job_id: int, attempt: int, exc: Exception) -> None:
        with self._connect() as conn, _txn(conn):
            conn.execute(
                "UPDATE jobs SET status = 'error', error = ?, updated_at = ?"
                " WHERE id = ? AND status = 'running' AND attempts = ?",
                (_sanitize_detail(exc), _now_iso(), job_id, attempt),
            )
        _LOG.warning("Falló el OCR del trabajo %s (%s).", job_id, type(exc).__name__)

    def retry(self, job_id: int) -> None:
        """Devuelve un trabajo fallido a la cola; KeyError si no existe."""
        with self._op_lock, self._connect() as conn, _txn(conn):
            row = conn.execute(
                "SELECT status FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if row is None:
                raise KeyError(job_id)
            status = row[0]
            if status == "running":
                raise ValueError(f"job {job_id} en marcha; reintentar tras el worker")
            if status == "review":
                raise ValueError("La fotografía ya tiene un resultado para revisión.")
            if status == "error":
                conn.execute(
                    "UPDATE jobs SET status = 'queued', error = NULL, updated_at = ?"
                    " WHERE id = ?",
                    (_now_iso(), job_id),
                )

    def assign(self, job_id: int, book_id: str) -> None:
        """Asigna libro solo a un job con book_id NULL y no en marcha."""
        if book_id is None:
            raise ValueError("book_id requerido")
        with self._op_lock, self._connect() as conn, _txn(conn):
            job = conn.execute(
                "SELECT status, book_id FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if job is None:
                raise KeyError(job_id)
            if conn.execute(
                "SELECT 1 FROM books WHERE id = ?", (book_id,)
            ).fetchone() is None:
                raise KeyError(book_id)
            status, current = job
            if current is not None:
                raise ValueError(
                    f"job {job_id} ya tiene libro; el enrutado es inmutable"
                )
            if status == "running":
                raise ValueError(f"job {job_id} en marcha; no se puede asignar")
            conn.execute(
                "UPDATE jobs SET book_id = ?, updated_at = ? WHERE id = ?",
                (book_id, _now_iso(), job_id),
            )

    def add_bracket(self, job_id: int, first: int, last: int) -> None:
        """Añade a la revisión un tramo de palabras elegido en la foto."""
        self._add_passage(job_id, first, last, underline=False)

    def add_underline(self, job_id: int, first: int, last: int) -> str:
        """Añade un subrayado manual pendiente y devuelve su identificador canónico."""
        return self._add_passage(job_id, first, last, underline=True)

    def _add_passage(self, job_id: int, first: int, last: int, *, underline: bool) -> str:
        from .contract import PageResult, Region
        from .passages import prepare_passage

        with self._op_lock, self._connect() as conn, _txn(conn):
            row = conn.execute("SELECT status, result FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                raise KeyError(job_id)
            if row[0] != "review":
                raise ValueError("Espera a que termine el OCR antes de añadir una cita.")
            result = PageResult.from_dict(json.loads(row[1]))
            words, text = prepare_passage(result.words, first, last, underline=underline)
            region_id = f"underline-manual-{words[0].id}-{words[-1].id}" if underline else f"bracket-{first}-{last}"
            if any(region.id == region_id for region in result.regions):
                return region_id
            left = min(word.bbox[0] for word in words)
            top = min(word.bbox[1] for word in words)
            right = max(x + w for x, _, w, _ in (word.bbox for word in words))
            bottom = max(y + h for _, y, _, h in (word.bbox for word in words))
            result.regions.append(Region(
                id=region_id, kind="underline" if underline else "bracket", subtype="manual" if underline else "pen",
                bbox=(left, top, right - left, bottom - top), text=text,
                word_ids=[word.id for word in words],
            ))
            conn.execute(
                "UPDATE jobs SET result = ?, updated_at = ? WHERE id = ?",
                (json.dumps(result.to_dict(), ensure_ascii=False), _now_iso(), job_id),
            )
            return region_id

    # -- recepción web -----------------------------------------------------

    def receive_upload(self, stream: Any, filename: str, book_id: str | None) -> None:
        """Publica una foto del cliente en la bandeja, sin sobrescribir.

        Usa el ``book_id`` explícito (nunca el activo implícito); acepta solo
        nombre base sin rutas. Valida contenido antes de escribir; el job lo
        creará ``.scan()``. ``stream`` debe ser binario y se lee con tope
        ``max_bytes``.
        """
        name = _safe_upload_name(filename)
        with self._op_lock:
            if book_id is not None:
                with self._connect() as conn:
                    exists = conn.execute(
                        "SELECT 1 FROM books WHERE id = ?", (book_id,)
                    ).fetchone()
                if exists is None:
                    raise KeyError(book_id)
            data = _read_bounded(stream, self.max_bytes)
            validate_photo(name, data)
            with _directory(self._inbox_dir) as root_fd:
                if book_id is None:
                    self._publish(root_fd, name, data)
                else:
                    if not re.fullmatch(r"[0-9a-f]{32}", book_id):
                        raise ValueError("El ID de libro es inválido.")
                    book_fd = os.open(book_id, _DIRECTORY_FLAGS, dir_fd=root_fd)
                    try:
                        self._publish(book_fd, name, data)
                    finally:
                        os.close(book_fd)

    @staticmethod
    def _publish(directory: int, name: str, data: bytes) -> None:
        with _temporary(directory, data) as temp:
            try:
                _rename_exclusive(directory, temp, name)
            except FileExistsError:
                path = Path(name)
                stem = path.stem.encode()[:190].decode(errors="ignore")
                unique = f"{stem}-{uuid.uuid4().hex}{path.suffix}"
                _rename_exclusive(directory, temp, unique)
        os.fsync(directory)

    # -- worker ------------------------------------------------------------

    @contextlib.contextmanager
    def worker(self) -> Iterator[Inbox]:
        """Instancia única por bandeja: flock no bloqueante + recuperación.

        Al entrar toma ``LOCK_EX|LOCK_NB`` sobre ``worker.lock`` (estado,
        fuera del checkout), recupera jobs 'running' a 'queued' (crash) y
        entrega la instancia; al salir libera el flock. La CLI debe envolver
        aquí sus llamadas a ``.scan()`` y ``.process_next()``; los servicios
        lector/escritor web comparten la misma instancia, cuyas operaciones
        públicas ya se serializan por llamada.
        """
        fd = os.open(
            self._lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600
        )
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("El candado de la bandeja debe ser un archivo regular privado.")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("Ya hay un worker activo para esta bandeja.") from exc
            with self._op_lock, self._connect() as conn, _txn(conn):
                conn.execute(
                    "UPDATE jobs SET status = 'queued', updated_at = ?"
                    " WHERE status = 'running'",
                    (_now_iso(),),
                )
            yield self
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
