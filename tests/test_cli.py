from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import pytest

from marginocr import cli as cli_module
from marginocr import launcher as launcher_module


def _make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="marginocr")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_health = sub.add_parser("health", help="Comprueba la salud de los componentes")
    p_health.add_argument("--lsq", type=Path, default=None)
    p_health.add_argument("--receiver-port", type=int, default=53317)
    return parser


def _health_args(lsq: Path | None = None, receiver_port: int = 53317) -> "object":
    parser = _make_parser()
    args = parser.parse_args(["health"])
    args.lsq = lsq
    args.receiver_port = receiver_port
    return args


def test_health_command_passes_with_components_ok(tmp_path, monkeypatch):
    args = _health_args()

    original_run = subprocess.run

    def fake_run(cmd, *a, **kw):
        if "tesseract" in cmd and "--list-langs" in cmd:
            class R:
                returncode = 0
                stdout = "eng\nspa\nosd\n"
            return R()
        if "--version" in cmd:
            class R2:
                returncode = 0
                stdout = "lsq 0.1.0\n"
            return R2()
        return original_run(cmd, *a, **kw)

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(launcher_module, "_lsq_binary", lambda lsq: Path("/fake/lsq"))
    monkeypatch.setattr(launcher_module, "_check_receiver_port", lambda port: None)

    result = cli_module._cmd_health(args)
    assert result == 0


def test_health_command_fails_on_missing_components(tmp_path, monkeypatch):
    args = _health_args()

    def fake_run(cmd, *a, **kw):
        class R:
            returncode = 1
            stdout = ""
            stderr = "error"
        return R()

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(launcher_module, "_lsq_binary", lambda lsq: (_ for _ in ()).throw(ValueError("no lsq")))

    result = cli_module._cmd_health(args)
    assert result == 1
