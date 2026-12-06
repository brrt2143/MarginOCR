"""Serialización JSON del contrato 1.0."""

from __future__ import annotations

import json
from pathlib import Path

from .contract import BookResult


def dump_book(book: BookResult, path: str | Path) -> Path:
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(book.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dest


def load_book(path: str | Path) -> BookResult:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return BookResult.from_dict(data)
