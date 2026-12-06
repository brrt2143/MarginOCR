"""Contrato de datos 1.0.

El motor y sus consumidores comparten este contrato. Un cambio incompatible
con el JSON publicado debe incrementar SCHEMA_VERSION.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Literal

SCHEMA_VERSION = "1.0"
ENGINE_NAME = "marginocr"

Kind = Literal["highlight", "underline", "circle", "margin_mark", "bracket"]
Subtype = str

BBox = tuple[int, int, int, int]


@dataclass
class Word:
    id: int
    text: str
    bbox: BBox
    conf: float
    line_id: int | None = None
    ocr_line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Word:
        bbox = tuple(data["bbox"])
        return cls(
            id=int(data["id"]),
            text=str(data["text"]),
            bbox=(int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])),
            conf=float(data.get("conf", 0.0)),
            line_id=data.get("line_id"),
            ocr_line=data.get("ocr_line"),
        )


@dataclass
class Region:
    id: str
    kind: Kind
    subtype: Subtype
    bbox: BBox
    polygon: list[list[int]] = field(default_factory=list)
    score: float = 0.0
    word_ids: list[int] = field(default_factory=list)
    text: str = ""
    confirmed: bool = False

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["bbox"] = list(self.bbox)
        # Alias de compatibilidad con `schema.py` (campo `color`).
        payload["color"] = self.subtype
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Region:
        bbox = tuple(data["bbox"])
        return cls(
            id=str(data["id"]),
            kind=data["kind"],
            subtype=str(data.get("subtype") or data.get("color") or "unknown"),
            bbox=(int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])),
            polygon=list(data.get("polygon") or []),
            score=float(data.get("score", 0.0)),
            word_ids=list(data.get("word_ids") or []),
            text=str(data.get("text") or ""),
            confirmed=bool(data.get("confirmed", False)),
        )


@dataclass
class Transform:
    original_width: int
    original_height: int
    working_width: int
    working_height: int
    deskew_angle_deg: float
    scale: float
    # Campos 1.0 aditivos (con default): los JSON previos siguen cargando.
    perspective_corrected: bool = False
    perspective_deviation: float = 0.0
    quarter_turn: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Transform:
        return cls(
            original_width=int(data["original_width"]),
            original_height=int(data["original_height"]),
            working_width=int(data["working_width"]),
            working_height=int(data["working_height"]),
            deskew_angle_deg=float(data.get("deskew_angle_deg", 0.0)),
            scale=float(data.get("scale", 1.0)),
            perspective_corrected=bool(data.get("perspective_corrected", False)),
            perspective_deviation=float(data.get("perspective_deviation", 0.0)),
            quarter_turn=int(data.get("quarter_turn", 0)),
        )


@dataclass
class PageResult:
    image_path: str
    page_number: int | None
    width: int
    height: int
    words: list[Word] = field(default_factory=list)
    regions: list[Region] = field(default_factory=list)
    transform: Transform | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "image_path": self.image_path,
            "page_number": self.page_number,
            "width": self.width,
            "height": self.height,
            "words": [w.to_dict() for w in self.words],
            "regions": [r.to_dict() for r in self.regions],
            "transform": self.transform.to_dict() if self.transform else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PageResult:
        transform = data.get("transform")
        return cls(
            image_path=str(data["image_path"]),
            page_number=data.get("page_number"),
            width=int(data["width"]),
            height=int(data["height"]),
            words=[Word.from_dict(w) for w in data.get("words") or []],
            regions=[Region.from_dict(r) for r in data.get("regions") or []],
            transform=Transform.from_dict(transform) if transform else None,
        )


@dataclass
class BookInfo:
    id: str
    title: str
    author: str = ""
    language: str = "spa+eng"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BookInfo:
        return cls(
            id=str(data.get("id") or "sin-titulo"),
            title=str(data.get("title") or "Sin título"),
            author=str(data.get("author") or ""),
            language=str(data.get("language") or "spa+eng"),
        )


@dataclass
class BookResult:
    book: BookInfo
    pages: list[PageResult] = field(default_factory=list)
    schema_version: str = SCHEMA_VERSION
    engine: str = ENGINE_NAME

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "engine": self.engine,
            "book": self.book.to_dict(),
            "pages": [p.to_dict() for p in self.pages],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BookResult:
        return cls(
            schema_version=str(data.get("schema_version") or SCHEMA_VERSION),
            engine=str(data.get("engine") or ENGINE_NAME),
            book=BookInfo.from_dict(data.get("book") or {}),
            pages=[PageResult.from_dict(p) for p in data.get("pages") or []],
        )


def confirmed_regions(regions: Iterable[Region]) -> list[Region]:
    return [r for r in regions if r.confirmed and r.text.strip()]
