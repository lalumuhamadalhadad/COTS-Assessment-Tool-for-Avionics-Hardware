"""Evidence grounding check: is the quoted evidence actually on the cited PDF page?

Used by the Review page (column `grounded`). Threshold comes from
config.json -> review.evidence_match_threshold.
"""
from __future__ import annotations

import re
from functools import lru_cache

from rapidfuzz import fuzz

from .adapters.pdf_utils import page_texts


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def make_page_lookup(pdf_dirs):
    @lru_cache(maxsize=64)
    def pages(doc):
        for folder in pdf_dirs:
            p = folder / f"{doc}.pdf"
            if p.exists():
                return tuple(_norm_text(t) for t in page_texts(p))
        return None
    return pages


def evidence_grounded(pages, page: int | None, evidence: str | None, thr: int):
    """True/False if checkable; None if no evidence, no text layer, or PDF not found."""
    if not evidence or pages is None:
        return None
    ev = _norm_text(evidence)
    if len(ev) < 4:
        return None
    if page is not None and 1 <= page <= len(pages):
        txt = pages[page - 1]
        if len(txt) < 20:
            return None
        return fuzz.partial_ratio(ev, txt) >= thr
    return False
