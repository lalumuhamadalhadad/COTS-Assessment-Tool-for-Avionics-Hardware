"""Normalisation + comparison rules (the written rules in docs/NORMALIZATION.md mirror this file).

normalize(field, value, unit) -> Norm(ok, kind, data, note)
compare(field, gt_norm, pred_norm, scoring_cfg) -> (match: bool, review: bool, reason: str, jaccard)
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from .fields import FIELD_BY_NAME, FieldSpec

UNIT_FACTORS = {
    "V": {"v": 1, "vdc": 1, "vac": 1, "volt": 1, "volts": 1, "mv": 1e-3, "kv": 1e3},
    "A": {"a": 1, "amp": 1, "amps": 1, "ampere": 1, "ma": 1e-3, "ua": 1e-6, "µa": 1e-6, "μa": 1e-6},
    "g": {"g": 1, "gr": 1, "gram": 1, "grams": 1, "kg": 1e3, "mg": 1e-3, "oz": 28.3495},
    "mm": {"mm": 1, "cm": 10, "m": 1000, "in": 25.4, "inch": 25.4, "inches": 25.4, '"': 25.4, "µm": 1e-3, "um": 1e-3},
    "bps": {"bps": 1, "baud": 1, "bd": 1, "bit/s": 1, "b/s": 1, "kbps": 1e3, "kbaud": 1e3, "kbit/s": 1e3,
            "kbd": 1e3, "mbps": 1e6, "mbaud": 1e6, "mbit/s": 1e6},
    "MHz": {"hz": 1e-6, "khz": 1e-3, "mhz": 1, "ghz": 1e3},
}
TEMP_UNITS = {"°c": "C", "c": "C", "degc": "C", "deg c": "C", "℃": "C", "celsius": "C", "º c": "C", "ºc": "C",
              "°f": "F", "f": "F", "℉": "F", "k": "K", "kelvin": "K"}

NUM_RE = re.compile(r"[-+]?\d+(?:[.,]\d+)*(?:[eE][-+]?\d+)?")


def _clean(s: str) -> str:
    return (s.replace("−", "-").replace("–", "-").replace("—", "-").replace(" ", " ")
             .replace("～", "~").strip())


def parse_num(tok: str) -> float | None:
    tok = tok.strip()
    if re.fullmatch(r"[-+]?\d{1,3}(,\d{3})+(\.\d+)?", tok):
        tok = tok.replace(",", "")
    elif tok.count(",") == 1 and "." not in tok:
        tok = tok.replace(",", ".")
    try:
        return float(tok)
    except ValueError:
        return None


def split_unit(value: str, unit: str | None) -> tuple[str, str | None]:
    """If unit is missing, take trailing letters from the value ('5V' -> '5', 'V')."""
    value = _clean(value)
    if unit:
        return value, _clean(unit)
    m = re.search(r"([A-Za-zµμ°º℃℉/\"]+(?:\s?[A-Za-z/]+)?)\s*$", value)
    if m and NUM_RE.search(value[:m.start()]):
        return value[:m.start()].strip(), m.group(1).strip()
    return value, None


def convert(x: float, unit: str | None, canonical: str | None, lipo_v: float = 3.7) -> tuple[float | None, str]:
    """Return (value in canonical unit or None, note)."""
    if canonical is None or unit is None:
        return x, "" if unit is None else f"unit '{unit}' ignored"
    u = unit.lower().strip().rstrip(".")
    if canonical == "°C":
        t = TEMP_UNITS.get(u)
        if t == "C" or u in ("", None):
            return x, ""
        if t == "F":
            return (x - 32) * 5 / 9, "converted F->C"
        if t == "K":
            return x - 273.15, "converted K->C"
        return None, f"unknown temperature unit '{unit}'"
    if canonical == "V" and u in ("s", "cell", "cells", "s lipo", "lipo"):
        return x * lipo_v, "cells->V (nominal)"
    f = UNIT_FACTORS.get(canonical, {}).get(u)
    if f is None:
        return None, f"unknown unit '{unit}' for {canonical}"
    return x * f, ""


@dataclass
class Norm:
    ok: bool
    data: object = None
    note: str = ""


def _expand_slash_series(value: str) -> str:
    """'DShot150/300/600' -> 'DShot150; DShot300; DShot600'."""
    def rep(m):
        prefix, nums = m.group(1), re.split(r"\s*/\s*", m.group(2))
        return "; ".join(prefix + n for n in nums)
    return re.sub(r"([A-Za-z][A-Za-z_\-]*?)(\d+(?:\s*/\s*\d+)+)", rep, value)


def _alias_lookup(key: str, aliases: dict):
    for k in (key, key.replace(" ", ""), key.replace("-", ""), key.replace(" ", "").replace("-", "")):
        if k in aliases:
            return aliases[k]
    toks = key.split()
    for k in range(len(toks) - 1, 0, -1):
        cand = " ".join(toks[:k])
        for c in (cand, cand.replace(" ", ""), cand.replace("-", "")):
            if c in aliases:
                return aliases[c]
    base = re.sub(r"[\s\-]*v?\d+(\.\d+)*$", "", key).strip()
    if base and base != key and base in aliases:
        return aliases[base]
    return None


def _list_items(value: str, spec: FieldSpec) -> frozenset:
    value = _expand_slash_series(value)
    value = re.sub(r"(?i)(bit|b|baud)\s*/\s*s\b", r"\1ps", value)
    parts = re.split(r"[;,/|\n]|\band\b", value, flags=re.I)
    out = set()
    for p in parts:
        p = p.strip().strip(".").lower()
        if not p:
            continue
        key = re.sub(r"[\s_]+", " ", p)
        canon = _alias_lookup(key, spec.aliases)
        out.add(canon or re.sub(r"[\s\-_.]", "", p).upper())
    return frozenset(out)


def normalize(field: str, value, unit, lipo_v: float = 3.7) -> Norm:
    spec = FIELD_BY_NAME[field]
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return Norm(True, None)
    value = str(value)

    if spec.ftype == "list":
        items = _list_items(value, spec)
        return Norm(bool(items), items)
    if spec.ftype == "text":
        return Norm(True, re.sub(r"[\s\-_]", "", _clean(value)).upper())

    v, u = split_unit(value, unit)
    if spec.ftype == "range":
        m = re.match(r"^\s*([-+]?\d[\d.,]*?)\s*(?:\.\.|to|~|-(?=\s*[-+]?\d)|\.{3})\s*([-+]?\d[\d.,]*)", v, flags=re.I)
        if m:
            nums = [parse_num(m.group(1)), parse_num(m.group(2))]
        else:
            toks = NUM_RE.findall(v)
            nums = [parse_num(toks[0])] * 2 if len(toks) == 1 else []
        if len(nums) != 2 or None in nums:
            return Norm(False, None, f"cannot parse range '{value}'")
        conv = [convert(n, u, spec.unit, lipo_v) for n in nums]
        if any(c[0] is None for c in conv):
            return Norm(False, None, conv[0][1] or conv[1][1])
        lo, hi = sorted(c[0] for c in conv)
        return Norm(True, (lo, hi), conv[0][1])
    if spec.ftype in ("number", "integer"):
        toks = NUM_RE.findall(v)
        if len(toks) != 1:
            return Norm(False, None, f"expected one number in '{value}'")
        n = parse_num(toks[0])
        if n is None:
            return Norm(False, None, f"cannot parse number '{value}'")
        if spec.ftype == "integer":
            return Norm(n == int(n), int(n), "" if n == int(n) else "non-integer count")
        c, note = convert(n, u, spec.unit, lipo_v)
        return Norm(c is not None, c, note)
    if spec.ftype == "dims":
        toks = [parse_num(t) for t in NUM_RE.findall(v)]
        if not toks or None in toks or len(toks) > 3:
            return Norm(False, None, f"cannot parse dims '{value}'")
        conv = [convert(t, u, spec.unit, lipo_v)[0] for t in toks]
        if None in conv:
            return Norm(False, None, f"unknown unit '{u}'")
        return Norm(True, tuple(sorted(conv)))
    raise ValueError(spec.ftype)


def _close(a: float, b: float, rel: float, abs_: float) -> bool:
    return abs(a - b) <= max(rel * max(abs(a), abs(b)), abs_)


def compare(field: str, g: Norm, p: Norm, sc: dict) -> tuple[bool, bool, str, float | None]:
    """Both g and p are non-null. Returns (match, needs_review, reason, list_jaccard)."""
    spec = FIELD_BY_NAME[field]
    rel, abs_ = sc.get("numeric_rel_tol", 0.01), sc.get("numeric_abs_tol", 1e-9)
    if not p.ok:
        return False, True, f"unparseable prediction: {p.note}", None
    if "cells->V" in (g.note + p.note) and g.note != p.note:
        review_cells = True
    else:
        review_cells = False

    if spec.ftype == "range":
        ok = _close(g.data[0], p.data[0], rel, abs_) and _close(g.data[1], p.data[1], rel, abs_)
        return ok, review_cells and not ok, "cells vs volts" if review_cells else "", None
    if spec.ftype == "number":
        ok = _close(g.data, p.data, rel, abs_)
        return ok, False, "", None
    if spec.ftype == "integer":
        return g.data == p.data, False, "", None
    if spec.ftype == "dims":
        if len(g.data) != len(p.data):
            return False, True, "different number of dimensions", None
        return all(_close(a, b, rel, 0.05) for a, b in zip(g.data, p.data)), False, "", None
    if spec.ftype == "list":
        inter, union = g.data & p.data, g.data | p.data
        j = len(inter) / len(union) if union else 1.0
        if g.data == p.data:
            return True, False, "", 1.0
        return False, j >= 0.5, f"partial list match (J={j:.2f})" if j >= 0.5 else "", j
    if spec.ftype == "text":
        score = fuzz.ratio(g.data, p.data)
        if score >= sc.get("text_match_threshold", 90):
            return True, False, "", None
        contained = g.data in p.data or p.data in g.data
        if contained or fuzz.partial_ratio(g.data, p.data) >= 90:
            return False, True, f"one name contains the other (similarity {score:.0f})", None
        return False, score >= sc.get("text_review_threshold", 60), f"text similarity {score:.0f}", None
    raise ValueError(spec.ftype)
