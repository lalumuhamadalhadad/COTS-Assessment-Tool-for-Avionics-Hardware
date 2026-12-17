"""PDF helpers (PyMuPDF): render pages to PNG, extract text per page."""
from __future__ import annotations

from pathlib import Path

import pymupdf


def page_count(pdf_path: Path) -> int:
    with pymupdf.open(pdf_path) as doc:
        return doc.page_count


def render_pages(pdf_path: Path, dpi: int = 120, max_pages: int | None = None) -> list[bytes]:
    """Return PNG bytes for each page (page i -> list index i-1)."""
    out = []
    with pymupdf.open(pdf_path) as doc:
        n = doc.page_count if max_pages is None else min(max_pages, doc.page_count)
        for i in range(n):
            pix = doc[i].get_pixmap(dpi=dpi)
            out.append(pix.tobytes("png"))
    return out


def page_texts(pdf_path: Path, max_pages: int | None = None) -> list[str]:
    with pymupdf.open(pdf_path) as doc:
        n = doc.page_count if max_pages is None else min(max_pages, doc.page_count)
        return [doc[i].get_text("text") for i in range(n)]


def chunks(seq_len: int, size: int) -> list[range]:
    return [range(s, min(s + size, seq_len)) for s in range(0, seq_len, size)]
