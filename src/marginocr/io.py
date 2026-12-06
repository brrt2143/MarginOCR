"""Carga y guardado de imágenes. Nunca sobrescribe el archivo original."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

PathLike = str | Path


def load_bgr(path: PathLike) -> np.ndarray:
    source = Path(path)
    try:
        return decode_bgr(source.read_bytes())
    except ValueError as exc:
        raise ValueError(f"No se pudo decodificar la imagen: {source}") from exc


def decode_bgr(data: bytes) -> np.ndarray:
    """Decodifica una imagen cuyos bytes ya fueron leídos."""
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("No se pudo decodificar la imagen.")
    return image


def save_image(path: PathLike, image: np.ndarray) -> Path:
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    suffix = dest.suffix.lower() or ".png"
    ok, buffer = cv2.imencode(suffix, image)
    if not ok:
        raise ValueError(f"No se pudo codificar la imagen: {dest}")
    dest.write_bytes(buffer.tobytes())
    return dest


def copy_bytes(src: PathLike, dest: PathLike) -> Path:
    source = Path(src)
    target = Path(dest)
    if source.resolve() == target.resolve():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    return target
