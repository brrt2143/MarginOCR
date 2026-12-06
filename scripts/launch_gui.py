#!/usr/bin/env python3
"""Lanzador gráfico de MarginOCR: inicia el servicio en segundo plano y abre el navegador."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = PROJECT_ROOT / ".venv" / "bin" / "python"
MARGINOCR = PROJECT_ROOT / ".venv" / "bin" / "marginocr"
STATUS_FILE = Path.home() / ".local" / "share" / "marginocr" / "daemon.json"


def ensure_service_running() -> str:
    """Inicia el servicio MarginOCR como daemon si no está corriendo."""
    # Si ya hay un servicio corriendo, lee su URL
    if STATUS_FILE.exists():
        try:
            import json
            data = json.loads(STATUS_FILE.read_text())
            if data.get("status") == "running":
                # Verifica que el puerto sigue abierto
                url = data["url"]
                try:
                    with urlopen(url, timeout=2) as resp:
                        if resp.status == 200:
                            return url
                except Exception:
                    pass
        except Exception:
            pass

    # Inicia el daemon
    print("Iniciando MarginOCR en segundo plano...")
    result = subprocess.run(
        [str(VENV_PYTHON), str(MARGINOCR), "start", "--daemon", "--demo-vault"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        print(f"Error al iniciar MarginOCR: {result.stderr}", file=sys.stderr)
        sys.exit(1)

    # Lee la URL del status file
    if not STATUS_FILE.exists():
        print("Error: no se creó el archivo de estado.", file=sys.stderr)
        sys.exit(1)
    import json
    data = json.loads(STATUS_FILE.read_text())
    return data["url"]


def open_browser(url: str) -> None:
    """Abre el navegador por defecto en la URL indicada."""
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception as exc:
        print(f"Aviso: no se pudo abrir el navegador automáticamente ({exc}).", file=sys.stderr)
        print(f"Abre manualmente: {url}")


def main() -> int:
    url = ensure_service_running()
    print(f"MarginOCR está listo en: {url}")
    open_browser(url)
    print("Puedes cerrar esta ventana. El servicio sigue en segundo plano.")
    print("Usa 'marginocr stop' para detenerlo.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())