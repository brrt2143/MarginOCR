"""Páginas sintéticas reproducibles. No sustituyen fotografías reales."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .contract import BBox, Region, Word
from .io import save_image

FONT_CANDIDATES = [
    "/usr/share/fonts/noto/NotoSerif-Regular.ttf",
    "/usr/share/fonts/liberation/LiberationSerif-Regular.ttf",
    "/usr/share/fonts/TTF/DejaVuSerif.ttf",
]

PAPER = (245, 238, 226)
INK = (28, 28, 28)
HIGHLIGHT_RGB = {
    "yellow": (255, 230, 80),
    "green": (120, 220, 120),
    "pink": (255, 150, 210),
    "orange": (255, 170, 70),
}


@dataclass
class SynthPage:
    name: str
    image: np.ndarray
    words: list[Word]
    regions: list[Region]
    lines: list[str] = field(default_factory=list)


def _font(size: int = 22) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).is_file():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _draw_text_line(
    draw: ImageDraw.ImageDraw,
    font: ImageFont.FreeTypeFont,
    text: str,
    x: int,
    y: int,
    word_id_start: int,
) -> list[Word]:
    words: list[Word] = []
    cursor = x
    wid = word_id_start
    for token in text.split(" "):
        box = draw.textbbox((cursor, y), token, font=font)
        w = box[2] - box[0]
        h = box[3] - box[1]
        draw.text((cursor, y), token, font=font, fill=INK)
        words.append(Word(id=wid, text=token, bbox=(box[0], box[1], w, h), conf=99.0))
        cursor = box[2] + 8
        wid += 1
    return words


def _blend_rect(rgb: np.ndarray, bbox: BBox, color: tuple[int, int, int], alpha: float) -> None:
    x, y, w, h = bbox
    roi = rgb[y : y + h, x : x + w]
    overlay = np.full_like(roi, color)
    blended = (alpha * overlay + (1 - alpha) * roi).astype(np.uint8)
    rgb[y : y + h, x : x + w] = blended


def _pencil_line(rgb: np.ndarray, x0: int, x1: int, y: int, rng: random.Random) -> BBox:
    ys: list[int] = []
    for x in range(x0, x1):
        jitter = int(round(math.sin(x / 7.0) * 1.4 + rng.uniform(-0.6, 0.6)))
        yy = y + jitter
        for t in range(-1, 2):
            if 0 <= yy + t < rgb.shape[0]:
                shade = 90 + rng.randint(-12, 18)
                rgb[yy + t, x] = (shade, shade, shade)
        ys.append(yy)
    return x0, min(ys) - 1, x1 - x0, max(ys) - min(ys) + 3


def _pen_line(rgb: np.ndarray, x0: int, x1: int, y: int, wavy: bool) -> BBox:
    color = (18, 22, 118)
    ys: list[int] = []
    for x in range(x0, x1):
        jitter = int(round(math.sin(x / 18.0) * 2.2)) if wavy else 0
        yy = y + jitter
        for t in range(0, 2):
            if 0 <= yy + t < rgb.shape[0]:
                rgb[yy + t, x] = color
        ys.append(yy)
    return x0, min(ys), x1 - x0, max(2, max(ys) - min(ys) + 2)


def _table(rgb: np.ndarray) -> None:
    h, w = rgb.shape[:2]
    color = (60, 60, 60)
    for x in (70, w // 2, w - 70):
        cv2.line(rgb, (x, 80), (x, h - 80), color, 1)
    for y in range(110, h - 80, 42):
        cv2.line(rgb, (70, y), (w - 70, y), color, 1)


def _shadow(rgb: np.ndarray) -> None:
    h, w = rgb.shape[:2]
    ramp = np.linspace(0.55, 1.0, w, dtype=np.float32)
    rgb[:] = (rgb.astype(np.float32) * ramp[None, :, None]).astype(np.uint8)


def _wrinkle(rgb: np.ndarray) -> None:
    h, w = rgb.shape[:2]
    for x in range(40, w - 40):
        y = int(h * 0.62 + 18 * math.sin(x / 28.0))
        rgb[y : y + 3, x] = (rgb[y : y + 3, x] * 0.7).astype(np.uint8)


def _circle(rgb: np.ndarray, bbox: BBox) -> BBox:
    x, y, w, h = bbox
    cx, cy = x + w // 2, y + h // 2
    r = max(w, h) // 2 + 8
    cv2.circle(rgb, (cx, cy), r, (20, 20, 20), 2)
    return cx - r, cy - r, 2 * r, 2 * r


def _margin_tick(rgb: np.ndarray, y: int) -> BBox:
    x, w, h = 28, 14, 10
    rgb[y : y + h, x : x + w] = (25, 25, 25)
    return x, y, w, h


def render_page(
    name: str,
    lines: list[str],
    *,
    highlights: list[tuple[int, str]] | None = None,
    underlines: list[tuple[int, str, str]] | None = None,
    circle_line: int | None = None,
    margin_line: int | None = None,
    table: bool = False,
    shadow: bool = False,
    wrinkle: bool = False,
    seed: int = 0,
    size: tuple[int, int] = (900, 1200),
) -> SynthPage:
    rng = random.Random(seed)
    width, height = size
    pil = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(pil)
    font = _font(22)
    origin_x, origin_y, line_h = 80, 110, 42
    words: list[Word] = []
    line_boxes: list[BBox] = []
    for i, line in enumerate(lines):
        y = origin_y + i * line_h
        line_words = _draw_text_line(draw, font, line, origin_x, y, len(words))
        words.extend(line_words)
        if line_words:
            x0 = line_words[0].bbox[0]
            x1 = line_words[-1].bbox[0] + line_words[-1].bbox[2]
            y0 = min(w.bbox[1] for w in line_words)
            y1 = max(w.bbox[1] + w.bbox[3] for w in line_words)
            line_boxes.append((x0, y0, x1 - x0, y1 - y0))
        else:
            line_boxes.append((origin_x, y, 100, 20))
        for w in line_words:
            w.line_id = i

    rgb = np.array(pil)
    gt: list[Region] = []
    rid = 1
    for line_i, color in highlights or []:
        x, y, w, h = line_boxes[line_i]
        bbox = (x - 4, y - 2, w + 8, h + 6)
        _blend_rect(rgb, bbox, HIGHLIGHT_RGB[color], 0.45)
        text = " ".join(ww.text for ww in words if ww.line_id == line_i)
        gt.append(
            Region(
                id=f"gt-h-{rid:03d}",
                kind="highlight",
                subtype=color,
                bbox=bbox,
                score=1.0,
                word_ids=[ww.id for ww in words if ww.line_id == line_i],
                text=text,
                confirmed=True,
            )
        )
        rid += 1

    for line_i, tool, style in underlines or []:
        x, y, w, h = line_boxes[line_i]
        y_ul = y + h + 4
        if tool == "pencil":
            bbox = _pencil_line(rgb, x, x + w, y_ul, rng)
        else:
            bbox = _pen_line(rgb, x, x + w, y_ul, wavy=(style == "wavy"))
        text = " ".join(ww.text for ww in words if ww.line_id == line_i)
        gt.append(
            Region(
                id=f"gt-u-{rid:03d}",
                kind="underline",
                subtype=tool,
                bbox=bbox,
                score=1.0,
                word_ids=[ww.id for ww in words if ww.line_id == line_i],
                text=text,
                confirmed=True,
            )
        )
        rid += 1

    if circle_line is not None:
        target = next(w for w in words if w.line_id == circle_line)
        bbox = _circle(rgb, target.bbox)
        gt.append(
            Region(
                id=f"gt-c-{rid:03d}",
                kind="circle",
                subtype="pen",
                bbox=bbox,
                score=1.0,
                word_ids=[target.id],
                text=target.text,
                confirmed=True,
            )
        )
        rid += 1

    if margin_line is not None:
        y = line_boxes[margin_line][1]
        bbox = _margin_tick(rgb, y)
        text = " ".join(ww.text for ww in words if ww.line_id == margin_line)
        gt.append(
            Region(
                id=f"gt-m-{rid:03d}",
                kind="margin_mark",
                subtype="pen",
                bbox=bbox,
                score=1.0,
                word_ids=[ww.id for ww in words if ww.line_id == margin_line],
                text=text,
                confirmed=True,
            )
        )

    if table:
        _table(rgb)
    if wrinkle:
        _wrinkle(rgb)
    if shadow:
        _shadow(rgb)

    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    return SynthPage(name=name, image=bgr, words=words, regions=gt, lines=lines)


LINES_ES = [
    "La memoria no es un archivo cerrado.",
    "Cada lectura abre una rendija nueva.",
    "El margen guarda lo que el texto calla.",
    "Subrayar es una forma de volver.",
    "Nada de esto viaja a un servidor ajeno.",
]

LINES_EN = [
    "The page keeps a quiet second voice.",
    "A pencil line can hold a whole argument.",
    "Ink is darker and thinner than graphite.",
    "Tables and shadows should not become quotes.",
    "This fixture is synthetic and labelled as such.",
]


def catalog(seed: int = 1) -> list[SynthPage]:
    pages = [
        render_page("highlight_yellow", LINES_ES, highlights=[(1, "yellow")], seed=seed),
        render_page(
            "highlight_colors",
            LINES_ES,
            highlights=[(0, "green"), (2, "pink"), (3, "orange")],
            seed=seed + 1,
        ),
        render_page("underline_pencil", LINES_ES, underlines=[(1, "pencil", "wavy")], seed=seed + 2),
        render_page("underline_pen_straight", LINES_EN, underlines=[(1, "pen", "straight")], seed=seed + 3),
        render_page("underline_pen_wavy", LINES_EN, underlines=[(2, "pen", "wavy")], seed=seed + 4),
        render_page(
            "underline_multiline",
            LINES_ES,
            underlines=[(1, "pencil", "wavy"), (2, "pencil", "wavy"), (3, "pen", "straight")],
            seed=seed + 5,
        ),
        render_page(
            "mixed",
            LINES_ES,
            highlights=[(0, "yellow")],
            underlines=[(3, "pencil", "wavy")],
            seed=seed + 6,
        ),
        render_page("no_marks", LINES_ES, seed=seed + 7),
        render_page("table_false_positive", LINES_EN, table=True, seed=seed + 8),
        render_page("shadow_wrinkle", LINES_EN, shadow=True, wrinkle=True, seed=seed + 9),
        render_page("circle_margin", LINES_ES, circle_line=1, margin_line=2, seed=seed + 10),
    ]
    return pages


def write_catalog(dest: Path, seed: int = 1) -> list[tuple[Path, SynthPage]]:
    dest.mkdir(parents=True, exist_ok=True)
    written: list[tuple[Path, SynthPage]] = []
    for page in catalog(seed=seed):
        path = dest / f"{page.name}.png"
        save_image(path, page.image)
        written.append((path, page))
    return written
