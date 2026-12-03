"""Familias de color de resaltadores, en HSV de OpenCV (H: 0-179).

Rangos inclusivos y no solapados entre familias. Para anadir una familia,
agregar su entrada aqui: el resto del motor no necesita cambios.
"""

from __future__ import annotations

COLOR_RANGES: dict[str, list[tuple[int, int]]] = {
    "orange": [(8, 19)],
    "yellow": [(20, 37)],
    "green": [(38, 87)],
    "blue": [(88, 131)],
    "purple": [(132, 149)],
    "pink": [(150, 179), (0, 7)],
}

FAMILY_ORDER = ("orange", "yellow", "green", "blue", "purple", "pink")

# Colores vivos para la imagen de diagnostico (BGR).
DIAGNOSTIC_BGR: dict[str, tuple[int, int, int]] = {
    "orange": (0, 140, 255),
    "yellow": (0, 255, 255),
    "green": (0, 255, 0),
    "blue": (255, 160, 0),
    "purple": (255, 0, 255),
    "pink": (203, 192, 255),
    "other": (255, 255, 255),
}


def classify_hue(hue: float) -> str:
    """Devuelve la familia cuyo rango contiene `hue`, o 'other'."""
    for family in FAMILY_ORDER:
        for lo, hi in COLOR_RANGES[family]:
            if lo <= hue <= hi:
                return family
    return "other"
