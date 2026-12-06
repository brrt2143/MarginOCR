"""Organiza una portada y sus páginas en una nota de captura local."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import quote

from PIL import Image, ImageOps

from .inbox import Inbox, _publish_new_file
from .review import END, START, _literal, _merge_section, _vault_directory, _write_note

CAPTURE = "01 Capturar"
ATTACHMENTS = "Adjuntos MarginOCR"


def cover_title(data: bytes, language: str) -> str:
    """Propone un título a partir del texto destacado en la parte superior."""
    import pytesseract

    with Image.open(io.BytesIO(data)) as original:
        image = ImageOps.autocontrast(ImageOps.grayscale(ImageOps.exif_transpose(original)))
        image.thumbnail((1800, 1800))
    width, height = image.size
    if width < 32 or height < 32:
        raise ValueError("La portada es demasiado pequeña. Indica --title para nombrar el álbum.")
    crops = (image.crop((width // 3, 0, width, height * 45 // 100)),
             image.crop((0, 0, width, height * 60 // 100)), image)
    candidates: dict[str, float] = {}
    for index, crop in enumerate(crops):
        text = pytesseract.image_to_data(
            crop, lang=language, config="--psm 11", output_type=pytesseract.Output.DICT, timeout=20,
        )
        lines: dict[tuple[int, int, int], list[int]] = {}
        for row, value in enumerate(text["text"]):
            if value.strip() and float(text["conf"][row]) >= 55:
                key = tuple(text[field][row] for field in ("block_num", "par_num", "line_num"))
                lines.setdefault(key, []).append(row)
        for rows in lines.values():
            label = " ".join(text["text"][row].strip() for row in rows).strip(" .,:;|–—-")
            letters = sum(char.isalpha() for char in label)
            if letters < 5 or len(label) > 110:
                continue
            line_height = sorted(text["height"][row] for row in rows)[len(rows) // 2]
            confidence = min(float(text["conf"][row]) for row in rows) / 100
            all_caps = 1.18 if label.isupper() else 1
            top_bonus = (1.25, 1.1, 1.0)[index]
            size_score = line_height * confidence * min(letters, 24) ** 0.35
            candidates[label] = max(candidates.get(label, 0), size_score * all_caps * top_bonus)
    if not candidates:
        raise ValueError("El OCR no obtuvo un título fiable. Indica --title con el texto de la portada.")
    title = max(candidates, key=candidates.get)
    return title.casefold().capitalize() if title.isupper() else title


def book_for_album(inbox: Inbox, title: str, author: str, language: str) -> str:
    matches = [
        book["id"] for book in inbox.books()
        if book["title"].casefold() == title.casefold() and book["author"].casefold() == author.casefold()
    ]
    if len(matches) > 1:
        raise ValueError("Ya hay más de un libro con ese título y autor en esta bandeja.")
    book_id = matches[0] if matches else inbox.add_book(title, author, language)
    inbox.select_book(book_id)
    return book_id


def _note_filename(title: str) -> str:
    safe = " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title).split()).strip(". ")
    if not safe or len(safe.encode("utf-8")) > 200:
        raise ValueError("Usa un título de portada más corto para nombrar la nota.")
    return safe + ".md"


def _put_photo(directory: int, name: str, data: bytes, digest: str) -> None:
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        temporary = f".marginocr-album-{os.urandom(12).hex()}.tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            _publish_new_file(directory, temporary, name)
            os.fsync(directory)
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
    else:
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size != len(data):
                raise ValueError("Un adjunto del álbum ya existe con contenido distinto.")
            hasher = hashlib.sha256()
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                hasher.update(chunk)
            if hasher.hexdigest() != digest:
                raise ValueError("Un adjunto del álbum ya existe con contenido distinto.")


def export_album(
    vault: Path, book_id: str, title: str, author: str, photos: Iterable[tuple[str, bytes]],
) -> Path:
    """Crea una nota de captura, con originales agrupados y sin citas sin revisar."""
    if not re.fullmatch(r"[0-9a-f]{32}", book_id):
        raise ValueError("ID de libro inválido.")
    name = _note_filename(title)
    gallery = Path(ATTACHMENTS) / book_id
    location = Path(CAPTURE) / gallery
    header = (
        "---\n"
        f"title: {json.dumps(title, ensure_ascii=False)}\n"
        f"author: {json.dumps(author, ensure_ascii=False)}\n"
        f"marginocr_album_id: {book_id}\n"
        "tags: [marginocr, capturas]\n---\n\n"
        f"# {_literal(title)}\n\n"
    )

    def merge(existing):
        if existing is not None and f"marginocr_album_id: {book_id}" not in existing.splitlines():
            raise ValueError(f"Ya existe una nota llamada {name} que pertenece a otro álbum.")
        links = []
        written = set()
        with _vault_directory(vault, location.as_posix()) as attachments_dir:
            for index, (suffix, data) in enumerate(photos):
                if suffix not in {".jpg", ".png"}:
                    raise ValueError("Tipo de adjunto inválido.")
                digest = hashlib.sha256(data).hexdigest()
                if digest in written:
                    continue
                written.add(digest)
                filename = digest + suffix
                _put_photo(attachments_dir, filename, data, digest)
                label = "Portada" if index == 0 else f"Foto {index}"
                links.append(f"![{label}]({quote((gallery / filename).as_posix())})")
        return _merge_section(existing, header, START + "\n\n" + "\n\n".join(links) + "\n\n" + END + "\n")

    with _vault_directory(vault, CAPTURE) as note_dir:
        _write_note(note_dir, name, merge)
    return vault / CAPTURE / name
