"""Círculos y marcas de margen.

HoughCircles sobre la página completa rodea letras y produce decenas de
falsos positivos. Se descarta. Se mantienen contornos de alta
circularidad del tamaño de una palabra y manchas compactas en márgenes.
"""

from __future__ import annotations

import cv2
import numpy as np

from .contract import Region, Word
from .preprocess import PagePreproc, normalize_illumination, to_gray


def detect_marks(
    image: np.ndarray,
    words: list[Word] | None = None,
    preproc: PagePreproc | None = None,
) -> list[Region]:
    if preproc is None:
        gray = to_gray(image)
        norm = normalize_illumination(gray)
    else:
        gray, norm = preproc.gray, preproc.norm
    height, width = gray.shape
    words = words or []
    regions: list[Region] = []
    regions.extend(_round_contours(norm, width, height, words))
    regions.extend(_margin_blobs(norm, width, height, words, raw_gray=gray))
    return regions


def _round_contours(gray: np.ndarray, width: int, height: int, words: list[Word]) -> list[Region]:
    edges = cv2.Canny(gray, 50, 140)
    edges = cv2.dilate(edges, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    out: list[Region] = []
    idx = 0
    for contour in contours:
        area = cv2.contourArea(contour)
        peri = cv2.arcLength(contour, True)
        if area < 180 or peri < 40:
            continue
        circularity = 4 * np.pi * area / (peri * peri)
        if circularity < 0.62:
            continue
        (_cx, _cy), radius = cv2.minEnclosingCircle(contour)
        if radius < 12 or radius > min(width, height) * 0.08:
            continue
        x = int(_cx - radius)
        y = int(_cy - radius)
        d = int(2 * radius)
        bbox = (x, y, d, d)
        if words:
            # Un círculo dibujado a mano rodea la palabra con holgura: la caja
            # de la palabra cabe dentro del círculo. Los glifos redondos ('o',
            # 'e') tras desenfoque o JPEG también producen contornos
            # circulares, pero su diámetro apenas supera a la propia letra.
            inside = [w for w in words if _word_inside_circle(w.bbox, bbox, slack=6)]
            if inside:
                if len(inside) > 2:
                    continue
                widest = max(max(w.bbox[2], w.bbox[3]) for w in inside)
                if d < widest + 12:
                    continue
            else:
                # El OCR a veces no lee la palabra rodeada: el trazo del
                # círculo parte el glifo y la palabra cae bajo el umbral de
                # confianza. Respaldo por tamaño relativo al texto: un círculo
                # dibujado mide al menos el doble de la altura de palabra
                # mediana; un anillo de glifo nunca llega.
                heights = [w.bbox[3] for w in words]
                median_h = float(np.median(heights)) if heights else 0.0
                if median_h <= 0 or d < 2.0 * median_h or d > 6.0 * median_h:
                    continue
                tops = [w.bbox[1] for w in words]
                bottoms = [w.bbox[1] + w.bbox[3] for w in words]
                if not min(tops) - 12 <= _cy <= max(bottoms) + 12:
                    continue
        idx += 1
        out.append(
            Region(
                id=f"c-{idx:03d}",
                kind="circle",
                subtype="pen",
                bbox=bbox,
                polygon=[[int(_cx), int(_cy)]],
                score=float(circularity),
            )
        )
        if idx >= 8:
            break
    return out


def _word_inside_circle(word_bbox: tuple[int, int, int, int], circle_bbox: BBox, slack: int = 6) -> bool:
    wx, wy, ww, wh = word_bbox
    cx, cy, cd, _ = circle_bbox[0], circle_bbox[1], circle_bbox[2], circle_bbox[3]
    return (
        wx >= cx - slack
        and wy >= cy - slack
        and wx + ww <= cx + cd + slack
        and wy + wh <= cy + cd + slack
    )


def _margin_blobs(
    gray: np.ndarray,
    width: int,
    height: int,
    words: list[Word],
    raw_gray: np.ndarray | None = None,
) -> list[Region]:
    left = int(width * 0.10)
    right = int(width * 0.90)
    if words:
        xs = [w.bbox[0] for w in words]
        x2s = [w.bbox[0] + w.bbox[2] for w in words]
        left = min(left, max(12, int(np.min(xs)) - 18))
        right = max(right, min(width - 12, int(np.max(x2s)) + 18))
    luminance = raw_gray if raw_gray is not None else gray
    binary = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        21,
        10,
    )
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    n, _labels, stats, _cents = cv2.connectedComponentsWithStats(binary, connectivity=8)
    out: list[Region] = []
    idx = 0
    for i in range(1, n):
        x, y, w, h, area = (int(stats[i, j]) for j in range(5))
        if area < 20 or area > 400:
            continue
        if w > 28 or h > 24:
            continue
        in_left = x + w <= left
        in_right = x >= right
        if not (in_left or in_right):
            continue
        if w / max(h, 1) > 3.5 or h / max(w, 1) > 4:
            continue
        if not _plausible_margin_blob(x, y, w, h, width, height, luminance, gray):
            continue
        idx += 1
        out.append(
            Region(
                id=f"m-{idx:03d}",
                kind="margin_mark",
                subtype="pen" if float(np.mean(gray[y : y + h, x : x + w])) < 90 else "pencil",
                bbox=(x, y, w, h),
                polygon=[[x, y], [x + w, y + h]],
                score=0.45,
            )
        )
    return out


def _plausible_margin_blob(
    x: int,
    y: int,
    w: int,
    h: int,
    width: int,
    height: int,
    luminance: np.ndarray,
    norm: np.ndarray,
) -> bool:
    """Filtra virutas de líneas impresas y textura de sombra.

    Cuatro señales de que el blob no es una marca dibujada en el margen:
    - toca el borde del encuadre: el warp con replicación de borde y la
      caída de luz generan fragmentos pegados al borde que no son tinta;
    - la columna por encima y por debajo es oscura: es un fragmento de una
      línea vertical larga (rejilla de tabla, lomo), no un trazo aislado;
    - la zona circundante es oscura en el gris SIN normalizar: vive dentro
      de una sombra, y la tinta real se dibuja sobre papel iluminado;
    - la tinta continúa lateralmente en su franja: es un trozo de un renglón
      horizontal de rejilla cuyo resto quedó fuera de la componente.
    """
    if x <= 5 or y <= 5 or x + w >= width - 5 or y + h >= height - 5:
        return False
    col_top = luminance[max(0, y - 3 * h) : y, x : x + w]
    col_bot = luminance[y + h : min(height, y + h + 3 * h), x : x + w]
    for col in (col_top, col_bot):
        if not col.size:
            continue
        # La línea de rejilla es fina (1-2 px) dentro de la ventana: la media
        # de la ventana la diluye; la columna más oscura la delata.
        if float(col.mean(axis=0).min()) < 140.0:
            return False
    sx0, sy0 = max(0, x - 10), max(0, y - 10)
    sx1, sy1 = min(width, x + w + 10), min(height, y + h + 10)
    surround = luminance[sy0:sy1, sx0:sx1]
    if surround.size and float(surround.mean()) < 150.0:
        return False
    # La tinta de lápiz y bolígrafo tiene núcleo oscuro (p25 ≲ 130). Las
    # virutas de líneas de rejilla difuminadas por JPEG y el filo de un
    # pliegue quedan en 160-180: gris, no tinta.
    vals = luminance[y : y + h, x : x + w].ravel()
    if vals.size and float(np.percentile(vals, 25)) > 140.0:
        return False
    if _line_continues(norm, x, y, w, h, width):
        return False
    return True


def _line_continues(norm: np.ndarray, x: int, y: int, w: int, h: int, width: int) -> bool:
    """True si la franja del blob tiene tinta inmediatamente a un lado.

    Un trazo aislado en el margen termina donde termina; un fragmento de
    renglón de rejilla sigue (con huecos de ≤ 6 px) más allá de sus bordes.
    Se mide sobre `norm` con umbral 215: los renglones de rejilla que el
    JPEG y el desenfoque dejaron débiles (norm ≈ 200-215 sobre papel 255)
    no siempre llegan al binario adaptativo, pero sí a este umbral.
    """
    y0, y1 = max(0, y), min(norm.shape[0], y + h)
    if y1 <= y0:
        return False
    row = (norm[y0:y1, :] < 215).max(axis=0)
    min_run = max(14, w)
    # Derecha: desde x+w+2 hacia adelante; izquierda: desde x-3 hacia atrás.
    # Ambos miden tinta ajena al blob; el propio trazo no cuenta.
    for start, step in ((x + w + 2, 1), (x - 3, -1)):
        run = 0
        gap = 0
        i = start
        while 0 <= i < width:
            if row[i]:
                run += 1
                gap = 0
            else:
                gap += 1
                # El JPEG y el desenfoque hacen añicos la línea de rejilla:
                # se toleran huecos de hasta 6 px. Un trazo aislado en el
                # margen tiene papel (>20 px) a ambos lados.
                if gap > 6:
                    break
            i += step
        if run > min_run:
            return True
    return False
