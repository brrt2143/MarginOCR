"""Arranque en primer plano de MarginOCR y su receptor externo."""

from __future__ import annotations

import json
import os
import re
import secrets
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

from .inbox import Inbox

LSQ_VERSION = "lsq 0.1.0"
AUTH_NAME = "launcher-auth.json"
PRIVATE_NETWORKS = tuple(IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


@dataclass(frozen=True)
class LaunchAuth:
    pin: str
    web_code: str
    web_secret: bytes


def _preflight(root: Path, *, lsq: Path | None, receiver_port: int, inbox_dir: Path) -> int:
    """Verifica que el entorno está listo antes de lanzar el receptor.

    Devuelve 0 si todo OK, 1 en caso contrario con mensajes útiles.
    """
    checks = []

    # 1. Python + OpenCV + Pillow
    try:
        import PIL  # noqa: F401
        import cv2  # noqa: F401
        checks.append(("Python + OpenCV + Pillow", True, ""))
    except ImportError as exc:
        checks.append(("Python + OpenCV + Pillow", False, f"falta: {exc}"))
        return 1

    # 2. Tesseract + idiomas
    try:
        result = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=5)
        langs = result.stdout.strip()
        if "spa" in langs and "eng" in langs:
            checks.append(("Tesseract spa+eng", True, langs.replace("\n", ", ")))
        else:
            checks.append(("Tesseract spa+eng", False, f"idiomas: {langs}"))
            return 1
    except Exception as exc:
        checks.append(("Tesseract", False, str(exc)))
        return 1

    # 3. lsq binario (versión 0.1.0)
    try:
        binary = _lsq_binary(lsq)
        version = subprocess.run([str(binary), "--version"], capture_output=True, text=True, timeout=4)
        if version.returncode == 0 and version.stdout.strip() == "lsq 0.1.0":
            checks.append(("lsq 0.1.0", True, str(binary)))
        else:
            checks.append(("lsq 0.1.0", False, version.stdout.strip() or version.stderr.strip()))
            return 1
    except ValueError as exc:
        checks.append(("lsq 0.1.0", False, str(exc)))
        return 1

    # 4. Puerto TCP
    try:
        _check_receiver_port(receiver_port)
        checks.append((f"Puerto TCP {receiver_port}", True, "disponible"))
    except RuntimeError as exc:
        checks.append((f"Puerto TCP {receiver_port}", False, str(exc)))
        return 1

    # 5. Data dir
    if not inbox_dir.exists():
        checks.append(("Data dir exists", False, f"faltan: {inbox_dir}"))
        return 1
    if not os.access(str(inbox_dir), os.W_OK):
        checks.append(("Data dir writable", False, f"no write permission on {inbox_dir}"))
        return 1

    print("Preflight passed:")
    for name, status, detail in checks:
        mark = "OK" if status else "FALLA"
        print(f"[{mark}] {name}: {detail}")

    return 0 if all(s for _, s, _ in checks) else 1


def read_auth(root: Path) -> LaunchAuth:
    path = root / AUTH_NAME
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="utf-8") as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > 1024):
            raise ValueError(f"{AUTH_NAME} debe ser un archivo privado del usuario (0600).")
        try:
            data = json.loads(handle.read(1025))
            pin, web_code, web_secret = data["pin"], data["web_code"], bytes.fromhex(data["web_secret"])
            if (not re.fullmatch(r"[1-9][0-9]{5}", pin)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{24}", web_code) or len(web_secret) != 32):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{AUTH_NAME} no contiene credenciales válidas.") from None
    return LaunchAuth(pin, web_code, web_secret)


def _auth(root: Path) -> LaunchAuth:
    try:
        return read_auth(root)
    except FileNotFoundError:
        pass
    data = {
        "pin": str(100000 + secrets.randbelow(900000)),
        "web_code": secrets.token_urlsafe(18),
        "web_secret": secrets.token_hex(32),
    }
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, prefix=".auth-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temporary, root / AUTH_NAME)
            directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            temporary.unlink(missing_ok=True)
    return read_auth(root)


def _ip_json(*args) -> list:
    try:
        result = subprocess.run(["ip", "-j", "-4", *args], capture_output=True, check=True, timeout=3)
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _lan_host(routes: list, interfaces: list) -> IPv4Address:
    addresses = {}
    for interface in interfaces:
        name = interface["ifname"]
        if name.startswith(("docker", "br-", "veth", "virbr", "tun", "tap", "wg", "tailscale")):
            continue
        for info in interface.get("addr_info", ()):
            address = IPv4Address(info["local"])
            if any(address in network for network in PRIVATE_NETWORKS):
                addresses.setdefault(name, []).append(address)
    for route in sorted(routes, key=lambda item: item.get("metric", 0)):
        if candidates := addresses.get(route.get("dev")):
            preferred = route.get("prefsrc")
            return next((address for address in candidates if str(address) == preferred), candidates[0])
    for name in sorted(addresses, key=lambda name: (not name.startswith(("wl", "en", "eth")), name)):
        return addresses[name][0]
    raise ValueError("No encontré una IPv4 de LAN. Conecta Wi-Fi o indica --host IPv4. Para pruebas usa 127.0.0.1.")


def _lsq_binary(explicit: Path | None) -> Path:
    local = Path(sys.executable).parent / "lsq"
    on_path = shutil.which("lsq")
    candidates = [explicit] if explicit is not None else [local, Path(on_path) if on_path else None]
    for candidate in candidates:
        if candidate is None or not candidate.is_file() or not os.access(candidate, os.X_OK):
            continue
        try:
            version = subprocess.run([candidate.resolve(), "--version"], capture_output=True, text=True, timeout=4)
        except (OSError, subprocess.SubprocessError):
            continue
        if version.returncode == 0 and version.stdout.strip() == LSQ_VERSION:
            return candidate.resolve()
    raise ValueError("Hace falta lsq 0.1.0. Ejecuta scripts/install-lsq o indica --lsq /ruta/a/lsq.")


@contextmanager
def _child(command, **kwargs):
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, start_new_session=True, **kwargs)
    try:
        yield proc
    finally:
        try:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGINT)
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


def _ready_child(stack: ExitStack, name: str, command: list):
    read_fd, write_fd = os.pipe()
    try:
        try:
            child = stack.enter_context(_child(command + ["--ready-fd", str(write_fd)], pass_fds=(write_fd,)))
        finally:
            os.close(write_fd)
        if not select.select([read_fd], [], [], 12)[0] or os.read(read_fd, 1) != b"1":
            raise RuntimeError(f"No se pudo iniciar {name}. Revisa el mensaje anterior.")
        return child
    finally:
        os.close(read_fd)


def _check_receiver_port(port: int) -> None:
    with socket.socket() as probe:
        try:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("0.0.0.0", port))
            probe.listen()
        except OSError as exc:
            raise RuntimeError(
                f"Puerto TCP {port} ocupado. Cierra el receptor LocalSend existente o usa --receiver-port."
            ) from exc


def _receiver_port(requested: int | None, web: int) -> int:
    if requested is not None:
        if not 1024 <= requested <= 65535 or requested == web:
            raise ValueError("Usa dos puertos distintos entre 1024 y 65535.")
        _check_receiver_port(requested)
        return requested
    for port in (53317, 53318):
        if port != web:
            try:
                _check_receiver_port(port)
            except RuntimeError:
                continue
            return port
    raise RuntimeError("TCP 53317 y 53318 no están disponibles. Usa --receiver-port para elegir otro.")


def _receiver_ready(receiver, port: int) -> None:
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if receiver.poll() is not None:
            break
        with socket.socket() as probe:
            probe.settimeout(0.2)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.15)
    raise RuntimeError(f"lsq no pudo abrir el puerto TCP {port}. Revisa su salida.")


def _interrupted(_signum, _frame):
    raise KeyboardInterrupt


def start(args, daemon=False, open_browser=False) -> int:
    if not 1024 <= args.port <= 65535:
        raise ValueError("Usa un puerto web entre 1024 y 65535.")
    host = args.host or _lan_host(_ip_json("route", "show", "default"), _ip_json("addr", "show", "up", "scope", "global"))
    if not host.is_loopback and not any(host in network for network in PRIVATE_NETWORKS):
        raise ValueError("Elige una IPv4 privada de LAN o loopback para la interfaz web.")
    binary = _lsq_binary(args.lsq)
    receiver_port = _receiver_port(args.receiver_port, args.port)
    inbox = Inbox(args.data_dir, inbox_dir=args.inbox_dir)
    vault = args.vault
    if vault is not None:
        vault = vault.expanduser().absolute()
        if not vault.is_dir():
            raise ValueError("La bóveda indicada debe ser una carpeta existente.")

    # Preflight: valida componentes antes de lanzar nada
    if _preflight(inbox.root, lsq=args.lsq, receiver_port=receiver_port, inbox_dir=inbox.directory) != 0:
        return 1

    url = f"http://{host}:{args.port}/"

    if daemon:
        # Daemon mode: start all three processes detached, wait for web readiness, print URL
        base = [sys.executable, "-m", "marginocr.cli"]
        directories = ["--data-dir", str(inbox.root), "--inbox-dir", str(inbox.directory)]

        worker = subprocess.Popen(
            base + ["watch", *directories],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=os.setsid,
        )
        auth = _auth(inbox.root)
        if args.demo_vault:
            vault = _private_child(inbox.root, "boveda-prueba")
        config = _private_child(inbox.root, "lsq")
        web_args = ["serve", *directories, "--host", str(host), "--port", str(args.port), "--launcher-auth"]
        if vault is not None:
            web_args.extend(["--vault", str(vault)])
        if args.allow_upload:
            web_args.append("--allow-upload")
        web = subprocess.Popen(
            base + web_args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=os.setsid,
        )
        receiver_env = {**os.environ, "LSQ_CONFIG_DIR": str(config)}
        receiver = subprocess.Popen(
            [binary, "--alias", "MarginOCR", "--port", str(receiver_port), "receive",
             "--dest", str(inbox.directory), "--yes", "--pin", auth.pin, "--max-size", "100M"],
            env=receiver_env,
        )
        # Wait for web server to be ready (poll port)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                conn_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                conn_sock.settimeout(0.5)
                conn_sock.connect(("127.0.0.1", args.port))
                conn_sock.close()
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError(f"Interfaz web no disponible en http://{host}:{args.port}/")

        # Write status file so UI can poll
        status_file = Path.home() / ".local/share/marginocr/daemon.json"
        with open(status_file, "w") as f:
            json.dump({
                "url": url,
                "web_port": args.port,
                "receiver_port": receiver_port,
                "status": "running",
                "started_at": time.time(),
            }, f, indent=2)

        print(f"\nInterfaz de revisión: {url}\nLocalSend: MarginOCR (TCP {receiver_port}) | PIN: {auth.pin}", flush=True)
        print(f"Código web: {auth.web_code}\nCtrl+C detiene MarginOCR.", flush=True)
        if sys.stdout.isatty() and not host.is_loopback and (qrencode := shutil.which("qrencode")):
            with suppress(OSError, subprocess.SubprocessError):
                subprocess.run([qrencode, "-t", "ANSIUTF8", "-m", "1", url], timeout=3)
        return 0

    # Foreground mode (existing behavior)
    print()
    base = [sys.executable, "-m", "marginocr.cli"]
    directories = ["--data-dir", str(inbox.root), "--inbox-dir", str(inbox.directory)]

    with ExitStack() as stack:
        for signum in (signal.SIGTERM, signal.SIGHUP):
            previous = signal.signal(signum, _interrupted)
            stack.callback(signal.signal, signum, previous)
        worker = _ready_child(stack, "el supervisor OCR", base + ["watch", *directories])
        auth = _auth(inbox.root)
        if args.demo_vault:
            vault = _private_child(inbox.root, "boveda-prueba")
        config = _private_child(inbox.root, "lsq")
        web_args = ["serve", *directories, "--host", str(host), "--port", str(args.port), "--launcher-auth"]
        if vault is not None:
            web_args.extend(["--vault", str(vault)])
        if args.allow_upload:
            web_args.append("--allow-upload")
        web = _ready_child(stack, "la interfaz web", base + web_args)
        receiver_env = {**os.environ, "LSQ_CONFIG_DIR": str(config)}
        receiver = stack.enter_context(_child([
            binary, "--alias", "MarginOCR", "--port", str(receiver_port), "receive",
            "--dest", str(inbox.directory), "--yes", "--pin", auth.pin, "--max-size", "100M",
        ], env=receiver_env))
        _receiver_ready(receiver, receiver_port)

        url = f"http://{host}:{args.port}/"
        print(f"\nInterfaz de revisión: {url}\nLocalSend: MarginOCR (TCP {receiver_port}) | PIN: {auth.pin}", flush=True)
        print(f"Código web: {auth.web_code}\nCtrl+C detiene MarginOCR.", flush=True)
        if sys.stdout.isatty() and not host.is_loopback and (qrencode := shutil.which("qrencode")):
            with suppress(OSError, subprocess.SubprocessError):
                subprocess.run([qrencode, "-t", "ANSIUTF8", "-m", "1", url], timeout=3)
        children = {"supervisor OCR": worker, "interfaz web": web, "lsq": receiver}
        while True:
            for name, child in children.items():
                if (status := child.poll()) is not None:
                    raise RuntimeError(f"{name} se detuvo (código {status}). Se cerraron los demás componentes.")
            time.sleep(0.25)


def _private_child(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, 0o700)
    finally:
        os.close(fd)
    return path


def status(args) -> int:
    """Muestra el estado del servicio en segundo plano."""
    status_file = Path.home() / ".local/share/marginocr/daemon.json"
    if not status_file.exists():
        print("Servicio no está ejecutándose.")
        return 1
    with open(status_file, "r") as f:
        data = json.load(f)
    print(f"Estado del servicio:")
    print(f"  URL: {data['url']}")
    print(f"  Puerto web: {data['web_port']}")
    print(f"  Puerto LocalSend: {data['receiver_port']}")
    print(f"  Estado: {data['status']}")
    return 0


def stop(args) -> int:
    """Detiene el servicio en segundo plano."""
    status_file = Path.home() / ".local/share/marginocr/daemon.json"
    if not status_file.exists():
        print("Servicio no está ejecutándose.")
        return 1
    # Kill all MarginOCR processes
    import signal
    for pid_dir in Path("/proc").iterdir():
        if not pid_dir.is_dir():
            continue
        try:
            with open(pid_dir / "cmdline", "r", encoding="latin-1") as f:
                cmdline = f.read().split("\x00")
                if "marginocr" in " ".join(cmdline):
                    os.kill(int(pid_dir.name), signal.SIGTERM)
        except (OSError, ValueError):
            continue
    # Remove status file
    with suppress(OSError):
        status_file.unlink()
    print("Servicio detenido.")
    return 0
