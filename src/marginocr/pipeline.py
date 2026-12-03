"""Orquesta carga, detectores, OCR, asociación y resultado por libro."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .associate import associate
from .contract import BookInfo, BookResult, PageResult, Region, Transform, Word
from .deskew import deskew
from .highlights import detect_highlights
from .io import decode_bgr, load_bgr
from .marks import detect_marks
from .ocr import ocr_words
from .preprocess import working_image
from .underlines import detect_underlines


def process_page(
    image_path: str | Path,
    *,
    page_number: int | None = None,
    lang: str = "spa+eng",
    words: list[Word] | None = None,
    detect_markings: bool = True,
    run_ocr: bool = True,
    max_side: int = 1600,
    image_bytes: bytes | None = None,
) -> PageResult:
    original = load_bgr(image_path) if image_bytes is None else decode_bgr(image_bytes)
    oh, ow = original.shape[:2]
    work, scale = working_image(original, max_side=max_side)
    work, angle = deskew(work)
    wh, ww = work.shape[:2]
    if words is None and run_ocr:
        words = ocr_words(work, lang=lang)
    elif words is None:
        words = []
    regions: list[Region] = []
    regions.extend(detect_highlights(work))
    regions.extend(detect_underlines(work, words))
    if detect_markings:
        regions.extend(detect_marks(work, words))
    regions = associate(regions, words)
    return PageResult(
        image_path=str(Path(image_path)),
        page_number=page_number,
        width=ww,
        height=wh,
        words=words,
        regions=regions,
        transform=Transform(
            original_width=ow,
            original_height=oh,
            working_width=ww,
            working_height=wh,
            deskew_angle_deg=float(angle),
            scale=float(scale),
        ),
    )


def process_book(
    image_paths: list[str | Path],
    *,
    title: str,
    author: str = "",
    book_id: str | None = None,
    language: str = "spa+eng",
    first_page: int | None = 1,
    words_per_page: list[list[Word]] | None = None,
    detect_markings: bool = True,
    run_ocr: bool = True,
) -> BookResult:
    from .export_md import slugify

    pages: list[PageResult] = []
    for i, path in enumerate(image_paths):
        number = None if first_page is None else first_page + i
        injected = None if words_per_page is None else words_per_page[i]
        pages.append(
            process_page(
                path,
                page_number=number,
                lang=language,
                words=injected,
                detect_markings=detect_markings,
                run_ocr=run_ocr if injected is None else False,
            )
        )
    info = BookInfo(
        id=book_id or slugify(title),
        title=title,
        author=author,
        language=language,
    )
    return BookResult(book=info, pages=pages)


def empty_page_result(image: np.ndarray, image_path: str) -> PageResult:
    h, w = image.shape[:2]
    return PageResult(image_path=image_path, page_number=None, width=w, height=h)
