# -*- coding: utf-8 -*-
"""Renumerar listas (1., a), 2.1…) al añadir o quitar elementos."""
import re

from .paragraphs import get_page_paragraphs
from .reflow import _rewrite_line


def _parse_label(text: str):
    """«(a)», «a)», «1.», «1.1.», «2.3)» → (prefijo, [partes], sufijo); None si no es de texto."""
    m = re.match(r"^(\(?)([A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*)([\.\)])$", text.strip())
    if not m:
        return None
    return m.group(1), m.group(2).split("."), m.group(3)


def _fmt_label(pre: str, parts: list, suf: str) -> str:
    return pre + ".".join(parts) + suf


def _step_part(part: str, delta: int):
    """Una parte de la etiqueta ±1: 3 → 4, c → d (z → aa)."""
    if part.isdigit():
        v = int(part) + delta
        return str(v) if v >= 1 else None
    if len(part) == 1 and part.isalpha():
        if delta > 0 and part in "zZ":
            return "aa" if part == "z" else "AA"
        c = ord(part) + delta
        return chr(c) if (part.isupper() and 65 <= c <= 90) or (part.islower() and 97 <= c <= 122) else None
    return None


def _next_label(text: str):
    """Etiqueta siguiente en la serie: a) → b), 1. → 2., 1.1. → 1.2.; None si no es de texto."""
    p = _parse_label(text)
    if p is None:
        return None
    nxt = _step_part(p[1][-1], +1)
    return None if nxt is None else _fmt_label(p[0], p[1][:-1] + [nxt], p[2])


def _renumber_series(doc, page_idx: int, after_y: float, first_old: str, delta: int, touched: set):
    """Desplaza delta (+1 al insertar un elemento, −1 al borrarlo) la etiqueta de cada
    elemento de la serie que empieza en el que valía `first_old`, y con él los de sus
    subniveles (si «2.» pasa a «3.», «2.1.» pasa a «3.1.»). Sigue por las páginas
    siguientes. Las viñetas y las listas de otro tipo se saltan; una etiqueta del mismo
    tipo y nivel que no sea la esperada (u otra de nivel superior) cierra la serie."""
    base = _parse_label(first_old)
    if base is None:
        return
    pre, parts0, suf = base
    depth = len(parts0)
    expected = first_old.strip()
    last_old = last_new = None
    for pno in range(page_idx, doc.page_count):
        for p in sorted(get_page_paragraphs(doc, pno), key=lambda q: q["bbox"][1]):
            if pno == page_idx and p["bbox"][1] <= after_y:
                continue
            lab = p.get("label")
            parsed = _parse_label(lab["text"]) if lab else None
            if parsed is None or (parsed[0], parsed[2]) != (pre, suf):
                continue                                   # viñeta o lista de otro tipo
            parts = parsed[1]
            span = {"bbox": lab["span"]["bbox"], "spans": [lab["span"]], "text": lab["span"]["text"]}
            if len(parts) == depth:
                if lab["text"].strip() != expected:
                    return
                stepped = _step_part(parts[-1], delta)
                nxt_old = _step_part(parts[-1], +1)
                if stepped is None or nxt_old is None:
                    return
                new_parts = parts[:-1] + [stepped]
                _rewrite_line(doc[pno], span, _fmt_label(pre, new_parts, suf))
                touched.add(pno)
                last_old, last_new = parts, new_parts
                expected = _fmt_label(pre, parts[:-1] + [nxt_old], suf)
            elif len(parts) > depth and last_old is not None and parts[:depth] == last_old:
                _rewrite_line(doc[pno], span, _fmt_label(pre, last_new + parts[depth:], suf))
                touched.add(pno)
            elif len(parts) < depth:
                return                                     # sube de nivel: acaba la serie


def _renumber_siblings(doc, page_idx: int, after_y: float, expected: str, touched: set):
    """Tras insertar un elemento con la etiqueta `expected`, los siguientes suben una posición."""
    _renumber_series(doc, page_idx, after_y, expected, +1, touched)


def _renumber_after_delete(doc, page_idx: int, after_y: float, deleted_label: str, touched: set):
    """Al borrar un elemento, el siguiente toma su etiqueta, el siguiente la del anterior…"""
    nxt = _next_label(deleted_label)
    if nxt is not None:
        _renumber_series(doc, page_idx, after_y, nxt, -1, touched)


def _subtree_bottom(doc, page_idx: int, para: dict, limit: float) -> float:
    """Dónde acaba un elemento de lista con todo lo que cuelga de él en la página: subniveles,
    viñetas y párrafos sangrados. Acaba al volver al margen, en un hermano del mismo nivel
    o en uno de nivel superior."""
    bottom = para["bbox"][3]
    lab = para.get("label")
    parsed = _parse_label(lab["text"]) if lab else None
    if parsed is None:
        return bottom
    pre, parts, suf = parsed
    for q in sorted(get_page_paragraphs(doc, page_idx), key=lambda r: r["bbox"][1]):
        if q["bbox"][1] <= para["bbox"][1] + 1:
            continue
        if q["bbox"][1] >= limit or q["bbox"][0] < para["bbox"][0] - 0.5:
            break
        ql = q.get("label")
        qp = _parse_label(ql["text"]) if ql else None
        if qp is not None and (qp[0], qp[2]) == (pre, suf) and len(qp[1]) <= len(parts):
            break
        bottom = max(bottom, q["bbox"][3])
    return bottom
