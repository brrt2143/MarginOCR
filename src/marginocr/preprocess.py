"""Preprocesado compartido: escala de trabajo e iluminación."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

MAX_SIDE = 1600


def working_image(image: np.ndarray, max_side: int = MAX_SIDE) -> tuple[np.ndarray, float]:
    h, w = image.shape[:2]
    side = max(h, w)
    if side <= max_side:
        return image, 1.0
    scale = max_side / side
    resized = cv2.resize(
        image,
        (int(w * scale), int(h * scale)),
        interpolation=cv2.INTER_AREA,
    )
    return resized, scale


def to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def normalize_illumination(gray: np.ndarray, sigma: float = 31.0) -> np.ndarray:
    """Fondo de iluminación por división con desenfoque gaussiano.

    A resolución plena a propósito: una variante a escala reducida (blur en
    copia de ~400 px y reescalado) ahorraba ~100 ms/página, pero cambiaba
    la respuesta en los bordes de sombra dura de fotos reales y hacía
    perder subrayados bajo sombra (regresión en test_perspective).
    """
    blur = cv2.GaussianBlur(gray, (0, 0), sigma)
    blur = np.maximum(blur, 1)
    norm = cv2.divide(gray, blur, scale=255)
    return norm


@dataclass
class PagePreproc:
    """Resultado compartido de to_gray + normalize_illumination.

    El GaussianBlur de la normalización es la operación más cara del
    pipeline (~100 ms/página a resolución de trabajo). Varios detectores
    necesitan exactamente la misma gray y norm; calcularlas una vez por
    página y pasarlas hacia abajo ahorra ese costo sin alterar ningún
    valor de píxel. Si un detector la recibe None, la calcula igual que
    antes (compatibilidad con llamadas directas).
    """

    gray: np.ndarray
    norm: np.ndarray


def page_preproc(image: np.ndarray) -> PagePreproc:
    gray = to_gray(image)
    return PagePreproc(gray=gray, norm=normalize_illumination(gray))
