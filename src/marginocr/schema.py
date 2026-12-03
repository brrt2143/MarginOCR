"""Contrato de datos versionado (schema marginocr/1).

Grok puede ampliar este formato anadiendo claves en `extra` o nuevos
`kind` de region (underline, circle, ...) sin romper el motor: los
consumidores deben ignorar claves desconocidas y respetar `schema`.
Si el contrato cambia de forma incompatible, subir a `marginocr/2`.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

SCHEMA_VERSION = "marginocr/1"
BBox = tuple[int, int, int, int]  # x, y, w, h


@dataclass
class Region:
    id: str
    bbox: BBox
    kind: str = "highlight"
    color: str = "unknown"
    score: float = 0.0
    area_px: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Word:
    id: str
    text: str
    bbox: BBox
    confidence: float
    region_id: str | None = None


@dataclass
class FragmentLine:
    bbox: BBox
    text: str


@dataclass
class Fragment:
    id: str
    region_id: str
    color: str
    text: str
    lines: list[FragmentLine] = field(default_factory=list)
    word_ids: list[str] = field(default_factory=list)


@dataclass
class PageResult:
    schema: str = SCHEMA_VERSION
    source_path: str = ""
    source_sha256: str = ""
    width: int = 0
    height: int = 0
    deskew_angle_deg: float = 0.0
    ocr_langs: str = ""
    ocr_psm: int = 0
    engine_version: str = ""
    regions: list[Region] = field(default_factory=list)
    words: list[Word] = field(default_factory=list)
    fragments: list[Fragment] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PageResult":
        """Carga tolerante: ignora claves desconocidas (contrato extensible)."""
        known = {f for f in cls.__dataclass_fields__}
        regions = [Region(**{k: v for k, v in r.items() if k in Region.__dataclass_fields__})
                   for r in data.get("regions", [])]
        words = [Word(**{k: v for k, v in w.items() if k in Word.__dataclass_fields__})
                 for w in data.get("words", [])]
        fragments = []
        for f in data.get("fragments", []):
            lines = [FragmentLine(**{k: v for k, v in ln.items() if k in FragmentLine.__dataclass_fields__})
                     for ln in f.get("lines", [])]
            payload = {k: v for k, v in f.items() if k in Fragment.__dataclass_fields__}
            payload["lines"] = lines
            fragments.append(Fragment(**payload))
        kwargs = {k: v for k, v in data.items() if k in known}
        result = cls(**kwargs)
        result.regions, result.words, result.fragments = regions, words, fragments
        return result
