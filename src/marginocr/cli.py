"""CLI de MarginOCR."""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import stat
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
    p_start_vault = p_start.add_mutually_exclusive_group()
    p_start_vault.add_argument("--vault", type=Path, help="Bóveda existente para exportación manual")
    p_start_vault.add_argument("--demo-vault", action="store_true", help="Usa la bóveda ficticia boveda-prueba")

    p_publish = sub.add_parser("publish", help="Publica archivos cuya transferencia ya terminó")
    p_publish.add_argument("images", type=Path, nargs="+")
    p_publish.add_argument("--book-id", help="Libro explícito. Si se omite, quedan sin asignar")
    for command in (p_watch, p_serve, p_publish, p_start):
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
    if args.cmd in {"watch", "serve", "publish", "start"}:
        try:
            if args.cmd == "start":
                from .launcher import start

                return start(args)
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
        pred_u = detect_underlines(page.image, page.words)
        pred_m = detect_marks(page.image, page.words)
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
