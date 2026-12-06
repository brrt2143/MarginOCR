"""MarginOCR: extracción local de marcas en páginas de libros."""

from .contract import SCHEMA_VERSION, BookResult, PageResult, Region, Word
from .pipeline import process_book, process_page

__all__ = [
    "SCHEMA_VERSION",
    "BookResult",
    "PageResult",
    "Region",
    "Word",
    "process_book",
    "process_page",
]

__version__ = "0.4.0b1"
