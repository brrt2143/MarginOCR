"""Escritura de resultados: JSON (schema marginocr/1) y Markdown para Obsidian."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .schema import SCHEMA_VERSION, PageResult


def write_json(result: PageResult, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.to_json(), encoding="utf-8")
    return path


def render_markdown(result: PageResult) -> str:
    stem = Path(result.source_path).stem if result.source_path else "pagina"
    created = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    colors = ", ".join(sorted({r.color for r in result.regions})) or "-"
    head = [
        f"# Fragmentos marcados — {stem}",
        "",
        f"- Fuente: `{result.source_path}`",
        f"- Fecha (UTC): {created}",
        f"- OCR: {result.ocr_langs} (psm {result.ocr_psm})",
        f"- Correccion de inclinacion: {result.deskew_angle_deg:+.2f} deg",
        f"- Regiones detectadas: {len(result.regions)} ({colors})",
        f"- Schema: {result.schema}",
        "",
    ]
    if not result.fragments:
        head.append("_No se detectaron marcas en esta pagina._")
        head.append("")
        return "\n".join(head)
    for i, frag in enumerate(result.fragments, start=1):
        head.append(f"## Fragmento {i} · {frag.color}")
        head.append("")
        head.append(f"> {frag.text}")
        head.append("")
    return "\n".join(head)


def write_markdown(result: PageResult, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown(result), encoding="utf-8")
    return path


def summary(result: PageResult) -> str:
    return json.dumps({
        "schema": SCHEMA_VERSION,
        "regions": len(result.regions),
        "words": len(result.words),
        "fragments": len(result.fragments),
    }, ensure_ascii=False)
