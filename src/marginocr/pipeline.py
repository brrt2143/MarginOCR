"""Orquesta carga, detectores, OCR, asociación y resultado por libro."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .associate import associate
from .contract import BookInfo, BookResult, PageResult, Region, Transform, Word
from .deskew import deskew
from .highlights import detect_highlights
from .io import decode_bgr, load_bgr
from .marks import detect_marks
from .ocr import ocr_words
from .perspective import correct_perspective
from .preprocess import page_preproc, working_image
from .underlines import detect_underlines


def rotate_quarter(image: np.ndarray, direction: int) -> np.ndarray:
    if direction == 1:
        return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
    if direction == -1:
        return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    return image


def _sideways_direction(words: list[Word]) -> int:
    letters = [word for word in words if len(word.text) >= 3 and word.text.isalpha()]
    if len(letters) < 10 or sum(h > w * 1.3 for _, _, w, h in (word.bbox for word in letters)) < 0.75 * len(letters):
        return 0
    line_width = float(np.median([word.bbox[2] for word in letters]))
    down = up = 0
    for first, second in zip(letters, letters[1:]):
        x, y, w, h = first.bbox
        next_x, next_y, next_w, next_h = second.bbox
        dx = next_x + next_w / 2 - x - w / 2
        dy = next_y + next_h / 2 - y - h / 2
        if abs(dx) <= line_width * 0.8 and abs(dy) > line_width:
            if dy > 0:
                down += 1
            else:
                up += 1
    if max(down, up) < 6 or max(down, up) < 3 * min(down, up):
        return 0
    return 1 if down > up else -1


def _prepare(image, max_side):
    work, scale = working_image(image, max_side=max_side)
    work, perspective_dev = correct_perspective(work)
    work, angle = deskew(work)
    return work, scale, perspective_dev, angle


def _readable_words(words: list[Word]) -> int:
    return sum(word.conf >= 70 and sum(char.isalpha() for char in word.text) >= 2 for word in words)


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
    recognizer=None,
) -> PageResult:
    original = load_bgr(image_path) if image_bytes is None else decode_bgr(image_bytes)
    oh, ow = original.shape[:2]
    work, scale, perspective_dev, angle = _prepare(original, max_side)
    quarter_turn = 0
    if words is None and run_ocr:
        recognize = recognizer or ocr_words
        words = recognize(work, lang=lang)
        quarter_turn = _sideways_direction(words)
        if quarter_turn:
            work, scale, perspective_dev, angle = _prepare(rotate_quarter(original, quarter_turn), max_side)
            words = recognize(work, lang=lang)
            readable = _readable_words(words)
            if not words or readable < len(words) / 2:
                opposite = _prepare(rotate_quarter(original, -quarter_turn), max_side)
                opposite_words = recognize(opposite[0], lang=lang)
                if _readable_words(opposite_words) > readable:
                    work, scale, perspective_dev, angle = opposite
                    words = opposite_words
                    quarter_turn = -quarter_turn
    elif words is None:
        words = []
    wh, ww = work.shape[:2]
    regions: list[Region] = []
    regions.extend(detect_highlights(work))
    # gray y norm (incluye el blur de ~100 ms) se calculan una sola vez y se
    # comparten entre los dos detectores que las usan.
    pre = page_preproc(work)
    mark_regions: list[Region] = detect_marks(work, words, preproc=pre) if detect_markings else []
    circle_boxes = [r.bbox for r in mark_regions if r.kind == "circle"]
    regions.extend(
        detect_underlines(work, words, exclude_bboxes=circle_boxes, preproc=pre)
    )
    regions.extend(mark_regions)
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
            perspective_corrected=perspective_dev > 0.0,
            perspective_deviation=float(perspective_dev),
            quarter_turn=quarter_turn,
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
