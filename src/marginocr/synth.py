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


def _pencil_dashes(rgb: np.ndarray, x0: int, x1: int, y: int, rng: random.Random) -> BBox:
    """Subrayado discontinuo a lápiz: trazos de ~16 px con huecos de ~6 px."""
    ys: list[int] = []
    x = x0
    while x < x1:
        end = min(x + 16, x1)
        for px in range(x, end):
            jitter = int(round(math.sin(px / 9.0) * 1.0 + rng.uniform(-0.5, 0.5)))
            yy = y + jitter
            for t in range(-1, 2):
                if 0 <= yy + t < rgb.shape[0]:
                    shade = 95 + rng.randint(-12, 16)
                    rgb[yy + t, px] = (shade, shade, shade)
            ys.append(yy)
        x = end + 6
    if not ys:
        return x0, y, x1 - x0, 3
    return x0, min(ys) - 1, x1 - x0, max(ys) - min(ys) + 3


def _pencil_skew(
    rgb: np.ndarray, x0: int, x1: int, y: int, rise: int, rng: random.Random
) -> BBox:
    """Subrayado inclinado: de (x0, y) a (x1, y - rise), trazo a lápiz."""
    ys: list[int] = []
    n = max(2, x1 - x0)
    for i in range(n):
        t = i / max(1, n - 1)
        yy = int(round(y - rise * t))
        xx = x0 + i
        shade = 100 + rng.randint(-10, 14)
        for t2 in range(-1, 2):
            if 0 <= yy + t2 < rgb.shape[0]:
                rgb[yy + t2, xx] = (shade, shade, shade)
        ys.append(yy)
    return x0, min(ys) - 1, x1 - x0, max(ys) - min(ys) + 3


def _pen_strike(rgb: np.ndarray, x0: int, x1: int, y: int) -> BBox:
    """Tachado: línea de bolígrafo que atraviesa el renglón."""
    cv2.line(rgb, (x0, y), (x1, y), (18, 22, 118), 2)
    return x0, y - 1, x1 - x0, 4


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


def _gutter(rgb: np.ndarray) -> None:
    """Sombra del lomo: banda oscura vertical con borde a la izquierda."""
    h, w = rgb.shape[:2]
    shade = np.ones((h, w), dtype=np.float32)
    edge = int(0.16 * w)
    soft = int(0.22 * w)
    shade[:, :edge] = 0.5
    shade[:, edge:soft] = np.linspace(0.5, 1.0, soft - edge, dtype=np.float32)[None, :]
    rgb[:] = (rgb.astype(np.float32) * shade[:, :, None]).astype(np.uint8)


def _crease(rgb: np.ndarray) -> None:
    """Pliegue diagonal: par claro/oscuro que cruza la página a unos 8 grados."""
    h, w = rgb.shape[:2]
    drop = int(w * math.tan(math.radians(8)))
    y0 = int(h * 0.55)
    cv2.line(rgb, (0, y0), (w, y0 - drop), (150, 148, 142), 1)
    cv2.line(rgb, (0, y0 + 2), (w, y0 - drop + 2), (255, 255, 252), 1)


def _flash(rgb: np.ndarray) -> None:
    """Sobreexposición local: mancha blanda quemada en el cuarto superior."""
    h, w = rgb.shape[:2]
    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.ellipse(mask, (int(0.68 * w), int(0.24 * h)), (int(0.16 * w), int(0.10 * h)), 15, 0, 360, 255, -1)
    mask = cv2.GaussianBlur(mask, (0, 0), 9)
    burn = np.clip(rgb.astype(np.float32) + mask[:, :, None].astype(np.float32) * 1.6, 0, 255)
    rgb[:] = burn.astype(np.uint8)


def _page_border(rgb: np.ndarray) -> None:
    """Marco oscuro alrededor de la página (mesa visible en el encuadre)."""
    h, w = rgb.shape[:2]
    b = int(0.05 * min(h, w))
    rgb[:b, :] = (40, 38, 34)
    rgb[h - b :, :] = (40, 38, 34)
    rgb[:, :b] = (40, 38, 34)
    rgb[:, w - b :] = (40, 38, 34)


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
    gutter: bool = False,
    crease: bool = False,
    flash: bool = False,
    border: bool = False,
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
        x0, x1 = x, x + w
        if style == "half":
            x0 = x + w // 2
        if style == "strike":
            bbox = _pen_strike(rgb, x, x1, y + h // 2)
        elif style == "dashed":
            bbox = _pencil_dashes(rgb, x0, x1, y_ul, rng)
        elif style == "skew":
            bbox = _pencil_skew(rgb, x0, x1, y_ul, 13, rng)
        elif style == "skew_steep":
            x1 = x0 + int(0.3 * w)
            bbox = _pencil_skew(rgb, x0, x1, y_ul, 12, rng)
        elif tool == "pencil":
            bbox = _pencil_line(rgb, x0, x1, y_ul, rng)
        else:
            bbox = _pen_line(rgb, x0, x1, y_ul, wavy=(style == "wavy"))
        covered = [
            ww
            for ww in words
            if ww.line_id == line_i
            and min(ww.bbox[0] + ww.bbox[2], x1) - max(ww.bbox[0], x0) > 4
        ]
        text = " ".join(ww.text for ww in covered)
        gt.append(
            Region(
                id=f"gt-u-{rid:03d}",
                kind="underline",
                subtype="strikethrough" if style == "strike" else tool,
                bbox=bbox,
                score=1.0,
                word_ids=[ww.id for ww in covered],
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
    if gutter:
        _gutter(rgb)
    if crease:
        _crease(rgb)
    if flash:
        _flash(rgb)
    if border:
        _page_border(rgb)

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
            "underline_halfword",
            LINES_ES,
            underlines=[(1, "pencil", "half")],
            seed=seed + 11,
        ),
        render_page(
            "underline_dashed",
            LINES_ES,
            underlines=[(2, "pencil", "dashed")],
            seed=seed + 12,
        ),
        render_page(
            "underline_skewed",
            LINES_ES,
            underlines=[(2, "pencil", "skew"), (3, "pencil", "skew_steep")],
            seed=seed + 13,
        ),
        render_page(
            "strikethrough_pen",
            LINES_EN,
            underlines=[(1, "pen", "strike")],
            seed=seed + 14,
        ),
        render_page(
            "highlight_underline_combo",
            LINES_ES,
            highlights=[(0, "yellow")],
            underlines=[(0, "pencil", "wavy")],
            seed=seed + 15,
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
        render_page("gutter_shadow", LINES_EN, gutter=True, seed=seed + 16),
        render_page("diagonal_crease", LINES_EN, crease=True, seed=seed + 17),
        render_page("flash_hotspot", LINES_EN, flash=True, seed=seed + 18),
        render_page("page_border", LINES_ES, border=True, seed=seed + 19),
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


def make_photo(
    page: np.ndarray,
    seed: int = 0,
    *,
    shadow: bool = False,
    rotation_deg: float | None = None,
    blur_px: float = 0.0,
    jpeg_quality: int | None = None,
    glare: bool = False,
    exposure: float = 1.0,
) -> np.ndarray:
    """Simula una fotografía real: página escorzada sobre fondo oscuro,
    con caída de luz lateral, viñeta y ruido de sensor. Determinista.

    Las coordenadas de words/región GT de la página original NO valen en
    la foto: sirven solo para comprobaciones de existencia. shadow=True
    añade una sombra dura con borde nítido en el lateral izquierdo (lomo).

    Degradaciones opcionales (todas desactivadas por defecto; el orden
    imita la física: exposición → reflejo → desenfoque → ruido → JPEG):
    - blur_px: desenfoque de enfoque fallido (Gaussiano, radio en px).
    - jpeg_quality: recompression JPEG (artefactos de bloque); None la omite.
    - glare: reflejo especular saturado (núcleo a 255), más duro que flash.
    - exposure: factor multiplicativo de luz (<1 = interior oscuro).
    """
    rng = random.Random(seed)
    noise = np.random.default_rng(seed)
    h, w = page.shape[:2]
    margin = int(0.14 * max(h, w))
    ch, cw = h + 2 * margin, w + 2 * margin
    background = np.full((ch, cw, 3), (34, 30, 26), dtype=np.uint8)
    grain = noise.normal(0.0, 6.0, size=(ch, cw, 1))
    background = np.clip(background.astype(np.float32) + grain, 0, 255).astype(np.uint8)

    center = np.array([cw / 2.0, ch / 2.0], dtype=np.float32)
    theta = math.radians(rotation_deg if rotation_deg is not None else rng.uniform(2.5, 5.5))
    rot = np.array(
        [[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]],
        dtype=np.float32,
    )
    src = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
    dst = np.empty((4, 2), dtype=np.float32)
    for i, (px, py) in enumerate(src):
        corner = np.array([px + margin, py + margin], dtype=np.float32)
        dst[i] = center + rot @ (corner - center)
    # Escorzado asimétrico: dos esquinas se meten hacia dentro.
    dst[0] += (rng.uniform(30, 70), rng.uniform(30, 80))
    dst[2] += (rng.uniform(20, 60), rng.uniform(20, 60))
    dst = np.clip(dst, 4, np.array([cw - 5, ch - 5], dtype=np.float32))

    matrix = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(
        page, matrix, (cw, ch), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0)
    )
    mask = cv2.warpPerspective(
        np.full((h, w), 255, dtype=np.uint8),
        matrix,
        (cw, ch),
        flags=cv2.INTER_LINEAR,
    )
    photo = np.where(mask[:, :, None] > 0, warped, background)

    # Caída de luz lateral (flash descentrado) + viñeta suave.
    xs = np.linspace(0.80, 1.0, cw, dtype=np.float32)[None, :]
    ys = np.clip(1.18 - np.linspace(0, 1, ch, dtype=np.float32)[:, None] * 0.36, 0.72, 1.0)
    photo = np.clip(photo.astype(np.float32) * (xs * ys)[:, :, None], 0, 255).astype(np.uint8)
    if shadow:
        edge = int(0.24 * cw)
        shade = np.ones((ch, cw), dtype=np.float32)
        shade[:, :edge] = 0.55
        ramp = cv2.GaussianBlur(shade, (0, 0), 1.2)
        photo = np.clip(photo.astype(np.float32) * ramp[:, :, None], 0, 255).astype(np.uint8)
    if exposure != 1.0:
        photo = np.clip(photo.astype(np.float32) * exposure, 0, 255).astype(np.uint8)
    if glare:
        photo = _specular_glare(photo, cw, ch, rng)
    if blur_px > 0.0:
        k = int(round(blur_px)) * 2 + 1
        photo = cv2.GaussianBlur(photo, (k, k), blur_px)
    photo = photo.astype(np.float32) + noise.normal(0.0, 2.5, size=photo.shape)
    photo = np.clip(photo, 0, 255).astype(np.uint8)
    if jpeg_quality is not None:
        ok, buf = cv2.imencode(".jpg", photo, [int(cv2.IMWRITE_JPEG_QUALITY), int(jpeg_quality)])
        if ok:
            photo = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    return photo


def _specular_glare(photo: np.ndarray, cw: int, ch: int, rng: random.Random) -> np.ndarray:
    """Reflejo especular saturado: elipse blanda cuyo núcleo se quema a 255.

    A diferencia del flash difuso (_flash), el núcleo pierde toda textura:
    ni tinta ni papel sobreviven dentro. Aparato típico con flash en papel
    brillante. Posición determinista por rng (semilla de la foto).
    """
    mask = np.zeros((ch, cw), dtype=np.float32)
    cx = int(rng.uniform(0.25, 0.75) * cw)
    cy = int(rng.uniform(0.2, 0.5) * ch)
    cv2.ellipse(mask, (cx, cy), (int(0.13 * cw), int(0.09 * ch)), rng.uniform(-20, 20), 0, 360, 1.0, -1)
    mask = cv2.GaussianBlur(mask, (0, 0), 12)
    out = photo.astype(np.float32) + mask[:, :, None] * 255.0
    return np.clip(out, 0, 255).astype(np.uint8)
