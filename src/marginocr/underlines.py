"""Subrayados a lápiz y bolígrafo: rectos, irregulares, discontinuos y multilínea.

Estrategia v0.2:
- realce previo al umbral con black-hat/top-hat de elemento horizontal:
  el black-hat responde a trazos oscuros más finos que el elemento y anula
  sombras amplias; el top-hat cubre tinta más clara que el papel
- binarización adaptativa a DOS escalas fusionadas: block 15 / C 4 para
  grafito débil y block 35 / C 10 para bolígrafo
- supresión de filas de texto por cajas OCR completas SIN borrar la franja
  de 3-5 px bajo la caja, donde puede vivir un subrayado pegado al renglón
  (o, sin OCR, bandas por perfil de proyección horizontal)
- apertura morfológica horizontal + HoughLinesP LOCAL por banda interlínea
  (ángulos ±15°, minLineLength ≈ 0.4·ancho de palabra, maxLineGap 10 px),
  con fusión de segmentos colineales para trazos discontinuos; la Hough
  global sigue descartada (ver docs/DECISIONES.md)
- componentes conectados con filtros de forma (longitud, delgadez)
- rechazo de tablas por líneas verticales
- clasificación lápiz/bolígrafo con percentiles de gris y cromía de los
  píxeles del trazo, no de la caja circundante
- asociación espacial con cajas OCR (en associate.py)
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from .contract import BBox, Region, Word
from .geometry import x_overlap_ratio
from .ocr import assign_line_ids
from .preprocess import normalize_illumination, to_gray

# Dos escalas de umbral adaptativo fusionadas: la fina atrapa grafito débil,
# la gruesa trazos firmes de bolígrafo.
BLOCK_FINE, C_FINE = 15, 4
BLOCK_COARSE, C_COARSE = 35, 10
# Umbral fijo sobre la respuesta black-hat/top-hat.
HAT_THRESHOLD = 45
HOUGH_MAX_ANGLE_DEG = 15.0
HOUGH_MAX_LINE_GAP = 10
HOUGH_WORD_FRACTION = 0.4  # minLineLength ≈ 0.4 · ancho de palabra
HOUGH_MERGE_ANGLE_DEG = 6.0
HOUGH_MERGE_OFFSET_PX = 4.0
BAND_SLACK_PX = 24  # margen X alrededor del ancho del renglón


def _line_band_mask(
    words: list[Word], shape: tuple[int, int], pad: int = 2, below: int = 0
) -> np.ndarray:
    """Bandas de texto por línea OCR: de minX a maxX y del borde superior al
    inferior del renglón. below=0: no se borra la franja de 3-5 px inmediatamente
    bajo la caja, porque un subrayado pegado al renglón puede empezar ahí; esa
    franja queda como zona de búsqueda del trazo. Borra también los conectores
    de línea base entre palabras, que las cajas individuales no cubren."""
    assign_line_ids(words)
    mask = np.zeros(shape, dtype=np.uint8)
    lines: dict[int, list[Word]] = {}
    for word in words:
        lines.setdefault(word.line_id, []).append(word)
    for group in lines.values():
        x0 = max(0, min(w.bbox[0] for w in group) - pad)
        x1 = min(shape[1], max(w.bbox[0] + w.bbox[2] for w in group) + pad)
        y0 = max(0, min(w.bbox[1] for w in group) - pad)
        y1 = min(shape[0], max(w.bbox[1] + w.bbox[3] for w in group) + below)
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = 255
    return mask


def _projection_text_mask(binary: np.ndarray) -> np.ndarray:
    """Sin OCR: bandas de texto por densidad de tinta por fila.

    Se borran tramos consecutivos de filas con tinta moderada (líneas de
    texto) y filas aisladas muy densas (reglas impresas). Las bandas finas
    de un subrayado se conservan. Red de seguridad aproximada.
    """
    density = binary.mean(axis=1) / 255.0
    rows = np.flatnonzero(density >= 0.04)
    mask = np.zeros(binary.shape, dtype=np.uint8)
    if rows.size == 0:
        return mask
    spans: list[tuple[int, int]] = []
    start = prev = int(rows[0])
    for r in rows[1:]:
        r = int(r)
        if r - prev > 1:
            spans.append((start, prev))
            start = r
        prev = r
    spans.append((start, prev))
    for y0, y1 in spans:
        thick = y1 - y0 + 1
        dense = float(density[y0 : y1 + 1].max())
        if thick >= 4 or dense >= 0.6:
            mask[y0 : y1 + 1, :] = 255
    return mask


def _projection_bands(text_mask: np.ndarray) -> list[tuple[int, int, int, int, float]]:
    """Sin OCR: bandas interlínea entre los tramos borrados por el perfil de
    proyección, a lo ancho de la página. mean_w se estima como fracción del
    ancho de banda para acotar minLineLength."""
    width = text_mask.shape[1]
    erased = np.flatnonzero(text_mask.max(axis=1) > 0)
    bands: list[tuple[int, int, int, int, float]] = []
    if erased.size == 0:
        return bands
    spans: list[tuple[int, int]] = []
    start = prev = int(erased[0])
    for r in erased[1:]:
        r = int(r)
        if r - prev > 1:
            spans.append((start, prev))
            start = r
        prev = r
    spans.append((start, prev))
    for i, (y0, y1) in enumerate(spans):
        band_y0 = y1 + 1
        band_y1 = spans[i + 1][0] - 2 if i + 1 < len(spans) else y1 + 30
        band_y1 = min(band_y1, band_y0 + 30)
        if band_y1 - band_y0 >= 3:
            bands.append((band_y0, band_y1, 0, width, 0.3 * width))
    return bands


def _vertical_table_mask(binary: np.ndarray) -> np.ndarray:
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(24, binary.shape[0] // 30)))
    return cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)


def _intersects_table(bbox: BBox, vertical: np.ndarray) -> bool:
    x, y, w, h = bbox
    band = vertical[max(0, y - 2) : y + h + 2, x : x + w]
    if band.size == 0:
        return False
    cols = np.where(band.max(axis=0) > 0)[0]
    if cols.size == 0:
        return False
    # Dos o más rayas verticales separadas: probable celda de tabla.
    gaps = np.diff(cols)
    splits = int(np.sum(gaps > 8))
    return splits >= 2 and w > vertical.shape[1] * 0.25


def _anchored_above(bbox: BBox, words: list[Word]) -> bool:
    """Un subrayado plausible tiene palabras encima: solape en X con alguna
    caja cuyo borde inferior quede justo por encima del trazo. Descarta
    trazos en zona vacía (arrugas, sombras, arcos sueltos)."""
    ux, uy, _uw, _uh = bbox
    for word in words:
        _wx, wy, _ww, wh = word.bbox
        bottom = wy + wh
        if bottom > uy + 2:
            continue
        if uy - bottom > max(14, wh * 0.9):
            continue
        if x_overlap_ratio(bbox, word.bbox) < 0.25:
            continue
        return True
    return False


def _hat_binary(norm: np.ndarray) -> np.ndarray:
    """Black-hat y top-hat con elemento horizontal, ANTES del umbral.

    El elemento (ancho, 5) elimina por cierre los trazos oscuros más finos
    que 5 px, de modo que la diferencia (cierre - imagen) responde a lo largo
    de todo el subrayado aunque la iluminación varíe; las sombras amplias, al
    ser mayores que el elemento, se cancelan. El top-hat añade tinta más
    clara que el papel. La respuesta se binariza con umbral fijo.
    """
    width = norm.shape[1]
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(21, width // 40) | 1, 5))
    blackhat = cv2.morphologyEx(norm, cv2.MORPH_BLACKHAT, kernel)
    tophat = cv2.morphologyEx(norm, cv2.MORPH_TOPHAT, kernel)
    boost = cv2.max(blackhat, tophat)
    _thresh, binary = cv2.threshold(boost, HAT_THRESHOLD, 255, cv2.THRESH_BINARY)
    return binary


def _stroke_binary(norm: np.ndarray) -> np.ndarray:
    """Umbral adaptativo a dos escalas fusionado con el realce hat."""
    fine = cv2.adaptiveThreshold(
        norm,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        BLOCK_FINE,
        C_FINE,
    )
    coarse = cv2.adaptiveThreshold(
        norm,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        BLOCK_COARSE,
        C_COARSE,
    )
    return cv2.bitwise_or(cv2.bitwise_or(fine, coarse), _hat_binary(norm))


def _horizontal_mask(strokes: np.ndarray) -> np.ndarray:
    h, w = strokes.shape
    dilate = cv2.dilate(strokes, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
    k1 = cv2.getStructuringElement(cv2.MORPH_RECT, (max(22, w // 40), 1))
    k2 = cv2.getStructuringElement(cv2.MORPH_RECT, (max(14, w // 60), 2))
    straight = cv2.morphologyEx(dilate, cv2.MORPH_OPEN, k1)
    irregular = cv2.morphologyEx(dilate, cv2.MORPH_OPEN, k2)
    return cv2.bitwise_or(straight, irregular)


def _line_rows(words: list[Word]) -> list[tuple[int, int, int, int, float]]:
    """Renglones OCR: (techo, fondo, x_izq, x_der, ancho medio de palabra)."""
    assign_line_ids(words)
    rows: dict[int, list[Word]] = {}
    for word in words:
        rows.setdefault(word.line_id, []).append(word)
    entries = []
    for group in rows.values():
        x0 = min(w.bbox[0] for w in group)
        x1 = max(w.bbox[0] + w.bbox[2] for w in group)
        y0 = min(w.bbox[1] for w in group)
        y1 = max(w.bbox[1] + w.bbox[3] for w in group)
        mean_w = float(np.mean([w.bbox[2] for w in group]))
        entries.append((y0, y1, x0, x1, mean_w))
    entries.sort()
    return entries


def _interline_bands(words: list[Word], shape: tuple[int, int]) -> list[tuple[int, int, int, int, float]]:
    """Bandas interlínea donde puede vivir un subrayado.

    Cada banda va de 1 px bajo el fondo de tinta del renglón hasta 2 px antes
    del techo del siguiente, con techo de altura acotado, y ±BAND_SLACK_PX en
    X alrededor del ancho del renglón. La franja de 3-5 px bajo la caja OCR
    queda dentro de la banda: ahí se busca el trazo, no se borra.
    """
    height, width = shape
    entries = _line_rows(words)
    if not entries:
        return []
    gaps = [b[0] - a[0] for a, b in zip(entries, entries[1:]) if b[0] > a[0]]
    line_gap = float(np.median(gaps)) if gaps else 2.5 * (entries[0][1] - entries[0][0])
    bands: list[tuple[int, int, int, int, float]] = []
    for i, (y0, y1, x0, x1, mean_w) in enumerate(entries):
        band_y0 = y1 + 1
        band_y1 = entries[i + 1][0] - 2 if i + 1 < len(entries) else y1 + int(1.2 * line_gap)
        band_y1 = min(band_y1, band_y0 + max(24, int(1.2 * line_gap)), height)
        bx0 = max(0, x0 - BAND_SLACK_PX)
        bx1 = min(width, x1 + BAND_SLACK_PX)
        if band_y1 - band_y0 >= 3 and bx1 > bx0:
            bands.append((band_y0, band_y1, bx0, bx1, mean_w))
    return bands


def _angle_deg(seg: tuple[int, int, int, int]) -> float:
    x1, y1, x2, y2 = seg
    return abs(math.degrees(math.atan2(y2 - y1, x2 - x1)))


def _slope(seg: tuple[float, float, float, float]) -> float:
    x1, y1, x2, y2 = seg
    if x2 == x1:
        return 0.0
    return (y2 - y1) / (x2 - x1)


def _collinear_with(
    m: list[float],
    seg: tuple[float, float, float, float],
    max_angle_deg: float,
    max_offset: float,
    max_gap: float,
) -> bool:
    if abs(_angle_deg((int(m[0]), int(m[1]), int(m[2]), int(m[3]))) - _angle_deg(seg)) > max_angle_deg:
        return False
    if seg[0] - m[2] > max_gap:
        return False
    slope = _slope(tuple(m))
    y_at = m[1] + slope * ((seg[0] + seg[2]) / 2.0 - m[0])
    center_y = (seg[1] + seg[3]) / 2.0
    return abs(y_at - center_y) <= max_offset


def _merge_collinear(
    segments: list[tuple[int, int, int, int]], max_gap: float
) -> list[tuple[int, int, int, int]]:
    """Fusiona segmentos casi horizontales y colineales: subrayados
    discontinuos (trazos separados, lápiz a saltos) pasan a una sola línea."""
    merged: list[list[float]] = []
    for seg in sorted(segments, key=lambda s: (s[0], s[1])):
        x1, y1, x2, y2 = (float(v) for v in seg)
        if x2 < x1:
            x1, y1, x2, y2 = x2, y2, x1, y1
        target = None
        for m in merged:
            if _collinear_with(m, (x1, y1, x2, y2), HOUGH_MERGE_ANGLE_DEG, HOUGH_MERGE_OFFSET_PX, max_gap):
                target = m
                break
        if target is None:
            merged.append([x1, y1, x2, y2])
            continue
        slope = _slope(tuple(target))
        nx1 = min(target[0], x1)
        nx2 = max(target[2], x2)
        target[1] = target[1] + slope * (nx1 - target[0])
        target[0] = nx1
        target[3] = target[1] + slope * (nx2 - target[0])
        target[2] = nx2
    return [(int(round(m[0])), int(round(m[1])), int(round(m[2])), int(round(m[3]))) for m in merged]


def _support_ratio(support: np.ndarray, seg: tuple[int, int, int, int]) -> float:
    """Fracción de puntos del segmento pintado que caen sobre tinta real
    (±1 px). Evita pintar puentes que la Hough inventó entre tramos ajenos."""
    x1, y1, x2, y2 = seg
    length = max(abs(x2 - x1), abs(y2 - y1))
    n = max(2, min(int(length), 400))
    xs = np.linspace(x1, x2, n)
    ys = np.linspace(y1, y2, n)
    xi = np.clip(np.round(xs).astype(int), 0, support.shape[1] - 1)
    yi = np.clip(np.round(ys).astype(int), 0, support.shape[0] - 1)
    hits = support[yi, xi] > 0
    return float(np.count_nonzero(hits)) / n


def _hough_band_mask(strokes: np.ndarray, bands: list[tuple[int, int, int, int, float]]) -> np.ndarray:
    """HoughLinesP LOCAL: una llamada por banda interlínea, nunca global.

    minLineLength ≈ 0.4·ancho de palabra del renglón, maxLineGap 10 px y
    ángulos ±15° respecto a la horizontal. Los segmentos colineales se
    fusionan antes de pintarse (grosor 2) en la máscara de trazos.
    """
    mask = np.zeros(strokes.shape, dtype=np.uint8)
    for y0, y1, x0, x1, mean_w in bands:
        roi = np.ascontiguousarray(strokes[y0:y1, x0:x1])
        if not roi.any():
            continue
        min_len = int(max(12.0, HOUGH_WORD_FRACTION * mean_w))
        found = cv2.HoughLinesP(
            roi,
            1,
            np.pi / 180,
            threshold=max(15, min_len // 2),
            minLineLength=min_len,
            maxLineGap=HOUGH_MAX_LINE_GAP,
        )
        if found is None:
            continue
        # Normalizar forma: puede ser (N, 1, 4) o (N, 4)
        if found.ndim == 3:  # (N, 1, 4)
            found = found.reshape(-1, 4)
        # found ahora es (N, 4)
        kept = []
        for seg in found:
            x1, y1, x2, y2 = int(seg[0]), int(seg[1]), int(seg[2]), int(seg[3])
            if _angle_deg((x1, y1, x2, y2)) <= HOUGH_MAX_ANGLE_DEG:
                kept.append((x1, y1, x2, y2))
        if not kept:
            continue
        max_gap = max(2 * HOUGH_MAX_LINE_GAP, min_len // 2)
        support = cv2.dilate(roi, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
        for seg in _merge_collinear(kept, max_gap):
            if _support_ratio(support, seg) < 0.3:
                continue
            cv2.line(mask, (x0 + seg[0], y0 + seg[1]), (x0 + seg[2], y0 + seg[3]), 255, 2)
    return mask


def _stroke_stats(
    gray: np.ndarray,
    bgr: np.ndarray,
    labels: np.ndarray,
    label: int,
    bbox: BBox,
) -> tuple[float, float, float, float, float]:
    x, y, w, h = bbox
    comp = labels[y : y + h, x : x + w] == label
    vals_g = gray[y : y + h, x : x + w][comp]
    mean_gray = float(np.mean(vals_g)) if vals_g.size else 255.0
    # Percentil 25: núcleo del trazo, robusto a bordes anti-aliased claros.
    p25_gray = float(np.percentile(vals_g, 25)) if vals_g.size else 255.0
    vals_c = bgr[y : y + h, x : x + w][comp]
    if vals_c.size:
        b_mean = float(np.mean(vals_c[:, 0]))
        g_mean = float(np.mean(vals_c[:, 1]))
        r_mean = float(np.mean(vals_c[:, 2]))
    else:
        b_mean = g_mean = r_mean = mean_gray
    return mean_gray, p25_gray, b_mean, g_mean, r_mean


def _classify_stroke(p25_gray: float, b: float, g: float, r: float) -> str:
    """Lápiz vs bolígrafo con estadísticas de los píxeles del trazo.

    Bolígrafo: azul dominante (con presencia azul absoluta, no solo relativa)
    o núcleo muy oscuro medido con el percentil 25, que no se deja arrastrar
    por los bordes anti-aliased como la media. El resto es lápiz; la cromía
    alta sin azul (portaminas de color, sepia) también cae en lápiz.
    """
    spread = max(b, g, r) - min(b, g, r)
    if b - max(r, g) >= 12 and b >= 45:
        return "pen"
    if p25_gray < 50 and spread <= 35:
        return "pen"
    return "pencil"


def _stroke_polygon(comp: np.ndarray, ox: int, oy: int, points: int = 8) -> list[list[int]]:
    ys, xs = np.nonzero(comp)
    if xs.size == 0:
        return [[ox, oy], [ox + comp.shape[1], oy]]
    order = np.argsort(xs)
    xs, ys = xs[order], ys[order]
    take = np.linspace(0, xs.size - 1, min(points, int(xs.size))).astype(int)
    return [[int(xs[t]) + ox, int(ys[t]) + oy] for t in take]


def _from_components(
    mask: np.ndarray,
    gray: np.ndarray,
    bgr: np.ndarray,
    vertical: np.ndarray,
    text_mask: np.ndarray,
    words: list[Word] | None = None,
) -> list[Region]:
    height, width = mask.shape
    n, labels, stats, _cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    regions: list[Region] = []
    idx = 0
    min_w = max(30, width // 30)
    max_h = max(10, height // 90)
    for i in range(1, n):
        x, y, w, h, area = (int(stats[i, j]) for j in range(5))
        if w < min_w or h < 2 or h > max_h:
            continue
        if w / h < 4:
            continue
        bbox = (x, y, w, max(h, 2))
        if y < height * 0.03 or y + h > height * 0.97:
            continue
        if w > width * 0.92:
            continue
        if _intersects_table(bbox, vertical):
            continue
        if words and not _anchored_above(bbox, words):
            continue
        comp = labels[y : y + h, x : x + w] == i
        if text_mask is not None:
            inside = text_mask[y : y + h, x : x + w] > 0
            frac = float(np.count_nonzero(comp & inside)) / max(1, float(np.count_nonzero(comp)))
            if frac > 0.35:
                continue
        _mean_gray, p25_gray, b_m, g_m, r_m = _stroke_stats(gray, bgr, labels, i, bbox)
        idx += 1
        long_enough = w > 2 * min_w
        regions.append(
            Region(
                id=f"u-{idx:03d}",
                kind="underline",
                subtype=_classify_stroke(p25_gray, b_m, g_m, r_m),
                bbox=bbox,
                polygon=_stroke_polygon(comp, x, y),
                score=0.55 + 0.2 * (1 if long_enough else 0),
            )
        )
    return regions


def detect_underlines(image: np.ndarray, words: list[Word] | None = None) -> list[Region]:
    gray = to_gray(image)
    norm = normalize_illumination(gray)
    binary = _stroke_binary(norm)
    if words:
        text_mask = _line_band_mask(words, gray.shape)
        bands = _interline_bands(words, gray.shape)
    else:
        text_mask = _projection_text_mask(binary)
        bands = _projection_bands(text_mask)
    strokes = cv2.bitwise_and(binary, cv2.bitwise_not(text_mask))
    horizontal = _horizontal_mask(strokes)
    hough = _hough_band_mask(strokes, bands)
    combined = cv2.bitwise_or(horizontal, hough)
    vertical = _vertical_table_mask(binary)
    return _from_components(combined, gray, image, vertical, text_mask, words)
