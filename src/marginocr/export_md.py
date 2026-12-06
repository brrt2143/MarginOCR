"""Exportación Markdown: una nota por libro, escrituras atómicas, sin duplicados."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from .contract import BookResult, PageResult, Region, confirmed_regions
from .io import copy_bytes

ID_RE = re.compile(r"marginocr:id=([0-9a-f]{12})")
START = "<!-- marginocr:start -->"
END = "<!-- marginocr:end -->"


def slugify(text: str) -> str:
    raw = (text or "sin-titulo").strip().lower()
    slug = re.sub(r"[^a-z0-9áéíóúüñ]+", "-", raw, flags=re.IGNORECASE)
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    return slug or "sin-titulo"


def quote_id(page_number: int | None, text: str) -> str:
    norm = " ".join((text or "").lower().split())
    payload = f"{page_number if page_number is not None else '?'}|{norm}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def existing_ids(markdown: str) -> set[str]:
    return set(ID_RE.findall(markdown))


def _wikilink(rel: Path) -> str:
    posix = rel.as_posix()
    return f"![[{posix}]]"


def _kind_label(region: Region) -> str:
    kinds = {
        "highlight": "resaltado",
        "underline": "subrayado",
        "circle": "círculo",
        "margin_mark": "marca de margen",
        "bracket": "corchetes",
    }
    subtypes = {
        "yellow": "amarillo",
        "green": "verde",
        "pink": "rosa",
        "orange": "naranja",
        "pencil": "lápiz",
        "pen": "bolígrafo",
        "mixed": "mixto",
        "unknown": "desconocido",
    }
    return f"{kinds.get(region.kind, region.kind)} ({subtypes.get(region.subtype, region.subtype)})"


def _copy_attachment(page: PageResult, vault: Path, book_id: str) -> Path | None:
    source = Path(page.image_path)
    if not source.is_file():
        return None
    digest = hashlib.sha1(source.read_bytes()).hexdigest()[:8]
    page_bit = f"p{page.page_number:03d}" if page.page_number is not None else "pxxx"
    dest = vault / "Adjuntos" / "marginocr" / book_id / f"{page_bit}-{digest}{source.suffix or '.jpg'}"
    if not dest.exists():
        copy_bytes(source, dest)
    return dest.relative_to(vault)


def render_quote(page: PageResult, region: Region, image_link: str | None) -> str:
    qid = quote_id(page.page_number, region.text)
    page_label = f"{page.page_number}" if page.page_number is not None else "?"
    lines = [
        f"## Página {page_label}",
        "",
        f"> {region.text}",
        "",
        f"- Marca: {_kind_label(region)}",
        f"- Región: `{region.id}`",
        f"- id: `<!-- marginocr:id={qid} -->`",
    ]
    if image_link:
        lines.append(f"- Imagen original: {_wikilink(Path(image_link))}")
    lines.append("")
    return "\n".join(lines)


def build_note_body(book: BookResult, vault: Path) -> tuple[str, list[str]]:
    info = book.book
    links: dict[str, str | None] = {}
    blocks: list[str] = []
    new_ids: list[str] = []
    for page in book.pages:
        rel = _copy_attachment(page, vault, info.id)
        links[page.image_path] = None if rel is None else rel.as_posix()
        for region in confirmed_regions(page.regions):
            qid = quote_id(page.page_number, region.text)
            new_ids.append(qid)
            blocks.append(render_quote(page, region, links[page.image_path]))
    header = [
        "---",
        f'title: "{info.title}"',
        f'author: "{info.author}"',
        f"marginocr_book_id: {info.id}",
        "tags: [marginocr, citas]",
        "---",
        "",
        f"# {info.title}",
        "",
        f"Autor: {info.author or 'desconocido'}",
        "",
        START,
        "",
    ]
    body = "\n".join(header) + "\n".join(blocks) + END + "\n"
    return body, new_ids


def merge_note(existing: str, book: BookResult, vault: Path) -> str:
    known = existing_ids(existing)
    additions: list[str] = []
    for page in book.pages:
        rel = _copy_attachment(page, vault, book.book.id)
        link = None if rel is None else rel.as_posix()
        for region in confirmed_regions(page.regions):
            qid = quote_id(page.page_number, region.text)
            if qid in known:
                continue
            known.add(qid)
            additions.append(render_quote(page, region, link))
    if not additions:
        return existing
    if START in existing and END in existing:
        prefix, rest = existing.split(START, 1)
        mid, suffix = rest.split(END, 1)
        return prefix + START + mid.rstrip() + "\n\n" + "\n".join(additions) + END + suffix
    return existing.rstrip() + "\n\n" + START + "\n\n" + "\n".join(additions) + END + "\n"


def export_book(book: BookResult, vault: Path) -> Path:
    vault = Path(vault)
    dest = vault / "Libros" / f"{book.book.id}.md"
    if dest.exists():
        merged = merge_note(dest.read_text(encoding="utf-8"), book, vault)
        atomic_write(dest, merged)
    else:
        body, _ids = build_note_body(book, vault)
        atomic_write(dest, body)
    return dest
