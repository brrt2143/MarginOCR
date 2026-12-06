"""CLI de MarginOCR."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import secrets
import stat
import subprocess
import sys
import time
from io import BytesIO
from ipaddress import IPv4Address
from pathlib import Path

from .diagnose import save_diagnosis
from .export_json import dump_book, load_book
from .export_md import export_book
from .io import load_bgr
from .pipeline import process_book, process_page
from .synth import write_catalog


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="marginocr", description="Extrae marcas de páginas de libros.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_page = sub.add_parser("process", help="Procesa una o más imágenes")
    p_page.add_argument("images", nargs="+")
    p_page.add_argument("--title", required=True)
    p_page.add_argument("--author", default="")
    p_page.add_argument("--book-id")
    p_page.add_argument("--page", type=int, default=1)
    p_page.add_argument("--lang", default="spa+eng")
    p_page.add_argument("-o", "--json", required=True)
    p_page.add_argument("--diagnose", help="Directorio para imágenes de diagnóstico")
    p_page.add_argument("--no-marks", action="store_true")
    p_page.add_argument("--no-ocr", action="store_true")

    p_exp = sub.add_parser("export", help="Exporta un JSON a la bóveda Obsidian")
    p_exp.add_argument("json_path")
    p_exp.add_argument("--vault", required=True)

    p_synth = sub.add_parser("synth", help="Genera páginas sintéticas")
    p_synth.add_argument("--out", default="fixtures/synth")

    p_eval = sub.add_parser("eval-synth", help="Evalúa detectores sobre sintéticos")
    p_eval.add_argument("--out", default="fixtures/synth")

    p_health = sub.add_parser("health", help="Comprueba la salud de todos los componentes (OCR, receptor, red)")
    p_health.add_argument("--lsq", type=Path, help="Ruta a lsq 0.1.0")
    p_health.add_argument("--receiver-port", type=int, default=53317, help="Puerto TCP de LocalSend a comprobar")

    p_watch = sub.add_parser("watch", help="Vigila la bandeja y procesa la cola OCR")
    p_watch.add_argument("--once", action="store_true", help="Escanea y vacía la cola una vez")
    p_watch.add_argument("--ready-fd", type=int, help=argparse.SUPPRESS)

    p_serve = sub.add_parser("serve", help="Abre la interfaz local de revisión")
    p_serve.add_argument("--host", type=IPv4Address, default=IPv4Address("127.0.0.1"))
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--vault", type=Path, help="Bóveda existente autorizada para exportación manual")
    p_serve.add_argument("--allow-upload", action="store_true", help="Activa la subida desde el navegador")
    p_serve.add_argument("--ready-fd", type=int, help=argparse.SUPPRESS)
    p_serve.add_argument("--launcher-auth", action="store_true", help=argparse.SUPPRESS)

    p_start = sub.add_parser("start", help="Inicia el receptor LocalSend, OCR y revisión móvil")
    p_start.add_argument("--host", type=IPv4Address, help="IPv4 de la interfaz web (detectada por defecto)")
    p_start.add_argument("--port", type=int, default=8765, help="Puerto de la interfaz web")
    p_start.add_argument("--receiver-port", type=int, help="Puerto TCP de LocalSend (automático: 53317 o 53318)")
    p_start.add_argument("--lsq", type=Path, help="Ruta a lsq 0.1.0")
    p_start.add_argument("--allow-upload", action="store_true", help="Habilita la subida desde el navegador")
    p_start.add_argument("--daemon", action="store_true", help="Inicia en segundo plano y devuelve el control (sin terminal)")
    p_start.add_argument("--open-browser", action="store_true", help="Abre el navegador por defecto tras iniciar")
    p_start_vault = p_start.add_mutually_exclusive_group()
    p_start_vault.add_argument("--vault", type=Path, help="Bóveda existente para exportación manual")
    p_start_vault.add_argument("--demo-vault", action="store_true", help="Usa la bóveda ficticia boveda-prueba")

    sub.add_parser("status", help="Muestra el estado del servicio en segundo plano")
    sub.add_parser("stop", help="Detiene el servicio en segundo plano")

    p_publish = sub.add_parser("publish", help="Publica archivos cuya transferencia ya terminó")
    p_publish.add_argument("images", type=Path, nargs="+")
    p_publish.add_argument("--book-id", help="Libro explícito. Si se omite, quedan sin asignar")
    p_album = sub.add_parser("album", help="Importa un libro físico y crea su nota con fotos en 01 Capturar")
    p_album.add_argument("cover", type=Path, help="Imagen de portada")
    p_album.add_argument("pages", type=Path, nargs="+", help="Fotografías interiores del mismo libro")
    p_album.add_argument("--vault", type=Path, required=True, help="Bóveda autorizada para copiar los originales")
    p_album.add_argument("--title", help="Título confirmado, para corregir el OCR de portada")
    p_album.add_argument("--author", default="", help="Autor confirmado")
    p_album.add_argument("--lang", default="spa+eng")
    for command in (p_watch, p_serve, p_publish, p_start, p_album):
        command.add_argument("--data-dir", type=Path, default=Path.home() / ".local/share/marginocr")
        command.add_argument("--inbox-dir", type=Path, help="Carpeta supervisada. Por defecto, data-dir/inbox")

    args = parser.parse_args(argv)
    if args.cmd == "process":
        return _cmd_process(args)
    if args.cmd == "export":
        book = load_book(args.json_path)
        dest = export_book(book, Path(args.vault))
        print(dest)
        return 0
    if args.cmd == "synth":
        written = write_catalog(Path(args.out))
        print(f"{len(written)} páginas en {args.out}")
        return 0
    if args.cmd == "eval-synth":
        return _cmd_eval(Path(args.out))
    if args.cmd == "health":
        return _cmd_health(args)
    if args.cmd == "status":
        from .launcher import status

        return status(args)
    if args.cmd == "stop":
        from .launcher import stop

        return stop(args)
    if args.cmd in {"watch", "serve", "publish", "start", "album"}:
        try:
            if args.cmd == "start":
                from .launcher import start

                # Pass daemon/open-browser flags through
                return start(args, daemon=args.daemon, open_browser=args.open_browser)
            return _cmd_inbox(args)
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            parser.exit(1, f"marginocr: {exc}\n")
        except KeyboardInterrupt:
            return 0
    return 1


def _cmd_inbox(args: argparse.Namespace) -> int:
    from .inbox import Inbox

    if args.cmd == "serve":
        if args.host.is_unspecified or args.host.is_multicast or not 1024 <= args.port <= 65535:
            raise ValueError("Usa una dirección IPv4 concreta y un puerto entre 1024 y 65535.")
        try:
            from waitress import create_server

            from .web import create_app
        except ImportError as exc:
            raise RuntimeError('Instala la interfaz con pip install -e ".[web]".') from exc
    inbox = Inbox(args.data_dir, inbox_dir=args.inbox_dir)
    if args.cmd == "album":
        return _cmd_album(args, inbox)
    if args.cmd == "publish":
        for source in args.images:
            inbox.receive_upload(_read_received(source, inbox.max_bytes), source.name, args.book_id)
            print(f"Publicado: {source.name}")
        return 0
    if args.cmd == "serve":
        auth = {}
        if args.launcher_auth:
            from .launcher import read_auth

            saved = read_auth(inbox.root)
            auth = {"token": saved.web_code, "secret_key": saved.web_secret}
        else:
            auth = {"token": secrets.token_urlsafe(18)}
        app = create_app(inbox, host=str(args.host), vault=args.vault, allow_upload=args.allow_upload, **auth)
        body_limit = app.config["MAX_CONTENT_LENGTH"]
        server = create_server(
            app, host=str(args.host), port=args.port, threads=4, connection_limit=32,
            max_request_body_size=body_limit, inbuf_overflow=body_limit, channel_timeout=45,
        )
        if args.ready_fd is None:
            print(f"Abre http://{args.host}:{args.port}/  |  Código de acceso: {auth['token']}", flush=True)
        _signal_ready(args.ready_fd)
        try:
            server.run()
        finally:
            server.close()
        return 0

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with inbox.worker():
        print(f"Bandeja: {inbox.directory}", flush=True)
        _signal_ready(args.ready_fd)
        if args.once:
            inbox.scan()
            time.sleep(inbox.settle_seconds)
        while True:
            inbox.scan()
            if inbox.process_next():
                continue
            if args.once:
                return 0
            time.sleep(1)


def _signal_ready(fd: int | None) -> None:
    if fd is not None:
        try:
            os.write(fd, b"1")
        finally:
            os.close(fd)


def _read_received(path: Path, max_bytes: int) -> BytesIO:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= max_bytes:
            raise ValueError("Publica únicamente archivos regulares de tamaño permitido.")
        data = handle.read(max_bytes + 1)
        after = os.fstat(handle.fileno())
    if (len(data), after.st_size, after.st_mtime_ns, after.st_ctime_ns) != (
        before.st_size, before.st_size, before.st_mtime_ns, before.st_ctime_ns
    ):
        raise ValueError("El archivo cambió durante la lectura. Espera a que finalice la transferencia.")
    return BytesIO(data)


def _cmd_album(args: argparse.Namespace, inbox) -> int:
    from .album import book_for_album, cover_title, export_album
    from .inbox import validate_photo

    vault = args.vault.expanduser().absolute()
    if not vault.is_dir():
        raise ValueError("Elige una carpeta existente para la bóveda del álbum.")
    cover = _read_received(args.cover, inbox.max_bytes).getvalue()
    cover_type = validate_photo(args.cover.name, cover)
    if args.title is None:
        suggestion = cover_title(cover, args.lang)
        if not sys.stdin.isatty():
            raise ValueError(f"Propuesta de la portada: {suggestion}. Confirma el título con --title.")
        try:
            entered = input(f"Título de la portada [{suggestion}]: ").strip()
        except EOFError:
            raise ValueError("Confirma el título de la portada con --title.") from None
        title = entered or suggestion
    else:
        title = args.title.strip()
    author = args.author.strip()
    if not title:
        raise ValueError("Indica un título para el álbum.")
    with inbox.worker():
        book_id = book_for_album(inbox, title, author, args.lang)
        book = next(book for book in inbox.books() if book["id"] == book_id)
        title, author = book["title"], book["author"]
        indexed = {job["sha256"]: job for job in inbox.jobs()}
        selected = set()
        cover_digest = hashlib.sha256(cover).hexdigest()
        for path in args.pages:
            stream = _read_received(path, inbox.max_bytes)
            raw = stream.getvalue()
            digest = hashlib.sha256(raw).hexdigest()
            if digest == cover_digest or digest in selected:
                continue
            validate_photo(path.name, raw)
            selected.add(digest)
            if digest in indexed:
                if indexed[digest]["book_id"] != book_id:
                    raise ValueError("Una de las fotos ya está registrada en otro libro o sin asignar.")
            else:
                inbox.receive_upload(stream, path.name, book_id)
        if not selected:
            raise ValueError("Se necesita al menos una foto interior distinta de la portada.")
        if any(digest not in indexed for digest in selected):
            inbox.scan()
            time.sleep(inbox.settle_seconds)
            inbox.scan()
        while inbox.process_next():
            pass
        jobs = [job for job in inbox.jobs() if job["book_id"] == book_id]
        if not selected.issubset({job["sha256"] for job in jobs}):
            raise ValueError("Una foto no se incorporó al álbum. Comprueba la bandeja antes de reintentar.")
        photos = _album_photos(inbox, cover_type, cover, jobs)
        note = export_album(vault, book_id, title, author, photos)
    review = [job for job in jobs if job["status"] == "review"]
    print(json.dumps({
        "titulo": title, "libro": book_id, "nota": str(note), "fotos": len(jobs) + 1,
        "paginas_en_revision": len(review),
        "regiones_con_texto": sum(bool(region["text"]) for job in review for region in job["result"]["regions"]),
        "errores_ocr": sum(job["status"] == "error" for job in jobs),
    }, ensure_ascii=False))
    return 0 if len(review) == len(jobs) else 1


def _album_photos(inbox, cover_type, cover, jobs):
    yield ".png" if cover_type == "png" else ".jpg", cover
    for job in jobs:
        suffix = ".png" if Path(job["name"]).suffix.lower() == ".png" else ".jpg"
        yield suffix, inbox.read_original(job)


def _cmd_process(args: argparse.Namespace) -> int:
    book = process_book(
        args.images,
        title=args.title,
        author=args.author,
        book_id=args.book_id,
        language=args.lang,
        first_page=args.page,
        detect_markings=not args.no_marks,
        run_ocr=not args.no_ocr,
    )
    dump_book(book, args.json)
    if args.diagnose:
        ddir = Path(args.diagnose)
        ddir.mkdir(parents=True, exist_ok=True)
        for page in book.pages:
            image = load_bgr(page.image_path)
            name = Path(page.image_path).stem + "-diag.png"
            save_diagnosis(image, page, ddir / name)
    print(json.dumps({"pages": len(book.pages), "json": args.json}, ensure_ascii=False))
    return 0


def _cmd_health(args) -> int:
    from .launcher import _lsq_binary, _receiver_port, _check_receiver_port

    ok = True
    checks = []

    # 1. Python / venv
    try:
        import PIL  # noqa: F401
        import cv2  # noqa: F401
        checks.append(("Python + OpenCV + Pillow", True, ""))
    except ImportError as exc:
        checks.append(("Python + OpenCV + Pillow", False, f"falta: {exc}"))
        ok = False

    try:
        import pytesseract  # noqa: F401
        checks.append(("pytesseract", True, ""))
    except ImportError as exc:
        checks.append(("pytesseract", False, f"falta: {exc}"))
        ok = False

    try:
        import flask  # noqa: F401
        checks.append(("Flask (web)", True, ""))
    except ImportError:
        checks.append(("Flask (web)", False, "opcional: pip install -e '.[web]'"))

    try:
        import waitress  # noqa: F401
        checks.append(("Waitress (servidor web)", True, ""))
    except ImportError:
        checks.append(("Waitress (servidor web)", False, "opcional: pip install -e '.[web]'"))

    # 2. Tesseract + idiomas
    try:
        result = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=5)
        langs = result.stdout.strip()
        if "spa" in langs and "eng" in langs:
            checks.append(("Tesseract spa+eng", True, langs.replace("\n", ", ")))
        else:
            checks.append(("Tesseract spa+eng", False, f"idiomas: {langs}"))
            ok = False
    except Exception as exc:
        checks.append(("Tesseract", False, str(exc)))
        ok = False

    # 3. lsq binario
    try:
        binary = _lsq_binary(args.lsq)
        version = subprocess.run([str(binary), "--version"], capture_output=True, text=True, timeout=4)
        if version.returncode == 0 and version.stdout.strip() == "lsq 0.1.0":
            checks.append(("lsq 0.1.0", True, str(binary)))
        else:
            checks.append(("lsq 0.1.0", False, version.stdout.strip() or version.stderr.strip()))
            ok = False
    except ValueError as exc:
        checks.append(("lsq 0.1.0", False, str(exc)))
        ok = False

    # 4. Puerto TCP
    try:
        _check_receiver_port(args.receiver_port)
        checks.append((f"Puerto TCP {args.receiver_port}", True, "disponible"))
    except RuntimeError as exc:
        checks.append((f"Puerto TCP {args.receiver_port}", False, str(exc)))
        ok = False

    print("=== Health Check MarginOCR ===")
    for name, status, detail in checks:
        mark = "OK" if status else "FALLA"
        print(f"[{mark}] {name}: {detail}")
    print()
    if ok:
        print("Todos los componentes están listos.")
        return 0
    print("Algunos componentes necesitan atención. Consulta docs/INTEGRACIONES.md.")
    return 1


def _cmd_eval(out: Path) -> int:
    from .associate import associate
    from .eval import format_scores, score_regions
    from .highlights import detect_highlights
    from .marks import detect_marks
    from .pipeline import process_page
    from .synth import catalog
    from .underlines import detect_underlines

    out.mkdir(parents=True, exist_ok=True)
    for page in catalog():
        from .io import save_image

        save_image(out / f"{page.name}.png", page.image)
        pred_h = detect_highlights(page.image)
        pred_m = detect_marks(page.image, page.words)
        circle_boxes = [r.bbox for r in pred_m if r.kind == "circle"]
        pred_u = detect_underlines(page.image, page.words, exclude_bboxes=circle_boxes)
        pred = associate(pred_h + pred_u + pred_m, page.words)
        gt_h = [r for r in page.regions if r.kind == "highlight"]
        gt_u = [r for r in page.regions if r.kind == "underline"]
        print(page.name)
        print("  " + format_scores("highlight", score_regions(gt_h, [r for r in pred if r.kind == "highlight"])))
        print("  " + format_scores("underline", score_regions(gt_u, [r for r in pred if r.kind == "underline"])))
        result = process_page(
            out / f"{page.name}.png",
            words=page.words,
            run_ocr=False,
        )
        confirmed = sum(1 for r in result.regions if r.confirmed)
        print(f"  confirmed={confirmed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
