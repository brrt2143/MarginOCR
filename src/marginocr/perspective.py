"""Corrección conservadora de perspectiva de páginas fotografiadas.

Una foto real de libro rara vez es frontal: la página aparece escorzada
sobre un fondo oscuro (mesa, tela). La corrección de perspectiva endereza
el cuadrilátero de la página antes del deskew y del OCR, de modo que los
renglones vuelven a ser horizontales y las bandas interlínea útiles.

Estrategia conservadora: solo se actúa cuando existe una evidencia clara
de página sobre fondo — contorno convexo de 4 vértices que ocupa entre el
25 % y el 99,5 % del encuadre y cuya geometría se separa de un rectángulo
al menos MIN_DEVIATION. Páginas que llenan el encuadre (escaneos, las
sintéticas actuales) quedan intactas: sin detección, sin warp, sin riesgo.
"""

from __future__ import annotations

import cv2
import numpy as np

# La página debe ocupar al menos este fraction del encuadre para creerse
# página (evita capturar un resaltado o una mancha).
MIN_PAGE_AREA_RATIO = 0.25
# Si ocupa casi todo el encuadre no hay fondo visible: nada que corregir.
MAX_PAGE_AREA_RATIO = 0.999
# Deformación mínima respecto a un rectángulo para justificar el warp (2 %).
MIN_DEVIATION = 0.02
# Escala a la que se analiza el encuadre (velocidad; el warp es a resolución plena).
ANALYSIS_MAX_SIDE = 360


def _order_corners(pts: np.ndarray) -> np.ndarray:
    """Devuelve los 4 vértices en orden TL, TR, BR, BL."""
    pts = pts.reshape(-1, 2).astype(np.float32)
    s = pts.sum(axis=1)
    d = pts[:, 1] - pts[:, 0]
    tl = pts[int(np.argmin(s))]
    br = pts[int(np.argmax(s))]
    tr = pts[int(np.argmin(d))]
    bl = pts[int(np.argmax(d))]
    return np.array([tl, tr, br, bl], dtype=np.float32)


def _quad_deviation(quad: np.ndarray) -> float:
    """Separación media de los vértices respecto a las esquinas de su caja
    contenedora, normalizada por la diagonal de esa caja. Un rectángulo
    perfecto puntúa 0.0; un escorzado pronunciado se acerca a 0.2-0.4."""
    quad = _order_corners(quad)
    x0, y0 = quad.min(axis=0)
    x1, y1 = quad.max(axis=0)
    w = max(x1 - x0, 1.0)
    h = max(y1 - y0, 1.0)
    diag = float(np.hypot(w, h))
    rect = np.array(
        [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.float32
    )
    offsets = np.linalg.norm(quad - rect, axis=1)
    return float(np.mean(offsets) / diag)


def find_page_quad(image: np.ndarray) -> np.ndarray | None:
    """Cuadrilátero de la página principal, o None si no hay evidencia clara.

    Busca el contorno de mayor área de la máscara clara (Otsu) que admita
    una aproximación convexa de 4 vértices. Todo el análisis se hace en una
    copia reducida; las coordenadas se devuelven a escala de la entrada.
    """
    h, w = image.shape[:2]
    scale = min(1.0, ANALYSIS_MAX_SIDE / max(h, w))
    small = cv2.resize(image, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) if small.ndim == 3 else small
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    _t, binary = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    best: np.ndarray | None = None
    best_area = 0.0
    frame_area = float(binary.shape[0] * binary.shape[1])
    for contour in contours:
        area = abs(cv2.contourArea(contour))
        if area < MIN_PAGE_AREA_RATIO * frame_area or area <= best_area:
            continue
        peri = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.02 * peri, True)
        if len(approx) != 4 or not cv2.isContourConvex(approx):
            continue
        best_area = area
        best = approx.reshape(-1, 2).astype(np.float32)
    if best is None:
        return None
    return _order_corners(best / scale)


def correct_perspective(
    image: np.ndarray, min_deviation: float = MIN_DEVIATION
) -> tuple[np.ndarray, float]:
    """Endereza la página si hay evidencia de escorzado; si no, la devuelve.

    Devuelve (imagen, desviación_corregida). Desviación 0.0 significa que no
    se aplicó warp. La salida conserva resolución plena y modo BGR.
    """
    quad = find_page_quad(image)
    if quad is None:
        return image, 0.0
    h, w = image.shape[:2]
    area_ratio = abs(cv2.contourArea(quad.astype(np.float32))) / float(w * h)
    if area_ratio < MIN_PAGE_AREA_RATIO or area_ratio > MAX_PAGE_AREA_RATIO:
        return image, 0.0
    deviation = _quad_deviation(quad)
    if deviation < min_deviation:
        return image, 0.0
    (tl, tr, br, bl) = quad
    out_w = int(round(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))))
    out_h = int(round(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))))
    # Acotar al tamaño de trabajo: nunca agrandar más allá del encuadre.
    out_w = int(np.clip(out_w, 32, w))
    out_h = int(np.clip(out_h, 32, h))
    dst = np.array(
        [[0, 0], [out_w - 1, 0], [out_w - 1, out_h - 1], [0, out_h - 1]],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(quad, dst)
    corrected = cv2.warpPerspective(
        image,
        matrix,
        (out_w, out_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return corrected, float(deviation)
