import importlib.util
from itertools import product
from pathlib import Path
from unittest.mock import Mock

import pytest


def test_markdown_bridge_keeps_legacy_defaults_and_forwards_export_options(monkeypatch):
    pytest.importorskip("flask")
    pytest.importorskip("waitress")
    source = Path(__file__).resolve().parents[1] / "android/app/src/main/python/marginocr_android.py"
    spec = importlib.util.spec_from_file_location("marginocr_android", source)
    android = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(android)
    inbox = object()
    renderer = Mock()
    renderer.book_markdown.return_value = ("libro-notas.md", "# Libro\n")
    factory = Mock(return_value=renderer)
    monkeypatch.setattr(android, "_inbox", inbox)
    monkeypatch.setattr(android, "Review", factory)

    assert android.book_markdown("libro") == "# Libro\n"
    factory.assert_called_once_with(inbox)
    renderer.book_markdown.assert_called_once_with("libro")
    for include_page, include_comments in product((True, False), repeat=2):
        options = {} if include_page and include_comments else {
            "include_page": include_page, "include_comments": include_comments,
        }
        renderer.book_markdown.reset_mock()
        assert android.book_markdown("libro", True, include_page, include_comments) == "libro-notas.md"
        assert android.book_markdown("libro", False, include_page, include_comments) == "# Libro\n"
        assert renderer.book_markdown.call_count == 2
        for call in renderer.book_markdown.call_args_list:
            assert call.args == ("libro",) and call.kwargs == options
