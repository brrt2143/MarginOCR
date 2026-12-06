from contextlib import contextmanager
import importlib.util
from pathlib import Path

import pytest


def test_android_worker_reports_failure_and_restarts(monkeypatch):
    pytest.importorskip("flask")
    pytest.importorskip("waitress")
    source = Path(__file__).resolve().parents[1] / "android/app/src/main/python/marginocr_android.py"
    spec = importlib.util.spec_from_file_location("marginocr_android", source)
    android = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(android)

    observations = []

    class PilotInbox:
        attempts = 0

        @contextmanager
        def worker(self):
            self.attempts += 1
            yield

        def scan(self):
            if self.attempts == 1:
                raise OSError("Fallo temporal del almacenamiento")
            observations.append(android._worker_notice)
            raise SystemExit

    def capture_notice(delay):
        assert delay > 0
        observations.append(android._worker_notice)

    monkeypatch.setattr(android, "sleep", capture_notice)
    inbox = PilotInbox()

    with pytest.raises(SystemExit):
        android._process(inbox)

    assert inbox.attempts == 2
    assert "se reintentará automáticamente" in observations[0]
    assert observations[1] is None
