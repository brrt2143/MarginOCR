import http.cookiejar
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from ipaddress import IPv4Address
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, build_opener

import pytest

from marginocr.launcher import AUTH_NAME, _auth, _check_receiver_port, _lan_host, _receiver_port, read_auth

PROJECT = Path(__file__).resolve().parents[1]


def test_lan_detection_uses_wifi_route_and_ignores_virtual_interfaces():
    interfaces = [
        {"ifname": "wlan0", "addr_info": [{"local": "192.168.1.8"}, {"local": "192.168.1.9"}]},
        {"ifname": "docker0", "addr_info": [{"local": "172.17.0.1"}]},
        {"ifname": "tun0", "addr_info": [{"local": "10.1.0.1"}]},
    ]
    routes = [
        {"dev": "tun0", "metric": 1},
        {"dev": "wlan0", "metric": 600, "prefsrc": "192.168.1.9"},
    ]
    assert _lan_host(routes, interfaces) == IPv4Address("192.168.1.9")
    assert _lan_host([], interfaces) == IPv4Address("192.168.1.8")
    with pytest.raises(ValueError, match="IPv4 de LAN"):
        _lan_host([], interfaces[1:])


def test_startup_credentials_are_stable_and_private(tmp_path):
    auth = _auth(tmp_path)
    assert auth == _auth(tmp_path) == read_auth(tmp_path)
    assert len(auth.pin) == 6 and auth.pin.isdigit()
    assert (tmp_path / AUTH_NAME).stat().st_mode & 0o777 == 0o600
    (tmp_path / AUTH_NAME).chmod(0o644)
    with pytest.raises(ValueError, match="privado"):
        read_auth(tmp_path)


def test_receiver_detects_an_existing_listener():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        with pytest.raises(RuntimeError, match=f"Puerto TCP {port} ocupado"):
            _check_receiver_port(port)


def test_receiver_can_choose_alternate_port(monkeypatch):
    def check(port):
        if port == 53317:
            raise RuntimeError("occupied")

    monkeypatch.setattr("marginocr.launcher._check_receiver_port", check)
    assert _receiver_port(None, 8765) == 53318
    with pytest.raises(RuntimeError, match="occupied"):
        _receiver_port(53317, 8765)
    with pytest.raises(ValueError, match="distintos"):
        _receiver_port(8765, 8765)


def _ports():
    with socket.socket() as first, socket.socket() as second:
        first.bind(("127.0.0.1", 0))
        second.bind(("127.0.0.1", 0))
        return first.getsockname()[1], second.getsockname()[1]


def _wait_for(predicate, launcher):
    for _ in range(120):
        if launcher.poll() is not None:
            pytest.fail(f"MarginOCR start terminó con código {launcher.returncode}")
        if value := predicate():
            return value
        time.sleep(0.1)
    pytest.fail("MarginOCR start no alcanzó el estado esperado")


def test_start_supervises_reception_ocr_and_web(tmp_path):
    pytest.importorskip("flask")
    pytest.importorskip("waitress")
    if not shutil.which("tesseract"):
        pytest.skip("Falta Tesseract")
    languages = subprocess.check_output(["tesseract", "--list-langs"], text=True).splitlines()
    if not {"spa", "eng"}.issubset(languages):
        pytest.skip("Faltan idiomas spa y eng")

    receiver = tmp_path / "lsq"
    receiver.write_text(f"""#!{sys.executable}
import socket
import sys
if sys.argv[1:] == ['--version']:
    print('lsq 0.1.0')
    sys.exit()
with socket.socket() as server:
    server.bind(('127.0.0.1', int(sys.argv[sys.argv.index('--port') + 1])))
    server.listen()
    while True:
        connection, address = server.accept()
        connection.close()
""", encoding="utf-8")
    receiver.chmod(0o700)

    web_port, receiver_port = _ports()
    data = tmp_path / "data"
    log = tmp_path / "start.log"
    url = f"http://127.0.0.1:{web_port}/"
    with log.open("w", encoding="utf-8") as handle:
        launcher = subprocess.Popen(
            [sys.executable, "-m", "marginocr.cli", "start", "--host", "127.0.0.1",
             "--port", str(web_port), "--receiver-port", str(receiver_port),
             "--data-dir", str(data), "--demo-vault", "--lsq", str(receiver)],
            stdout=handle, stderr=subprocess.STDOUT,
        )
        try:
            _wait_for(lambda: f"Interfaz de revisión: {url}" in log.read_text(), launcher)
            client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
            login = client.open(url).read()
            csrf = re.search(rb'name="csrf" value="([^"]+)"', login)[1].decode()
            form = urlencode({"csrf": csrf, "token": read_auth(data).web_code}).encode()
            assert b"Bandeja de entrada" in client.open(url + "acceso", data=form).read()

            source = PROJECT / "fixtures/synth/highlight_yellow.png"
            staged = data / "inbox" / ".lsq-test.part"
            staged.write_bytes(source.read_bytes())
            assert b"telefono.png" not in client.open(url).read()
            staged.rename(staged.with_name("telefono.png"))

            def processed():
                page = client.open(url, timeout=3).read()
                return b"telefono.png" in page and b"Para revisar" in page

            _wait_for(processed, launcher)
            assert (data / "boveda-prueba").is_dir()
            assert not list((data / "boveda-prueba").rglob("*.md"))
        finally:
            if launcher.poll() is None:
                launcher.send_signal(signal.SIGHUP)
            launcher.wait(timeout=15)

    assert launcher.returncode == 0
    for port in (web_port, receiver_port):
        with socket.socket() as probe:
            assert probe.connect_ex(("127.0.0.1", port)) != 0
