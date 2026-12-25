# -*- coding: utf-8 -*-
"""Encabezados, pies y zona útil de las páginas."""
import re

_GEO_CACHE: dict = {}


def _size_key(rect) -> tuple:
    return (round(rect.width), round(rect.height))


def _norm_text(text: str) -> str:
    """Texto sin dígitos ni espacios de más, para reconocer el mismo pie en otra página."""
    return re.sub(r"\d+", "#", " ".join(text.split())).lower()[:30]


def _norm_lines(doc, i: int) -> list:
    """(y0, y1, texto normalizado) de cada línea de texto de la página i."""
    out = []
    for b in doc[i].get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        for ln in b["lines"]:
            text = "".join(s["text"] for s in ln["spans"])
            if text.strip():
                out.append((ln["bbox"][1], ln["bbox"][3], _norm_text(text)))
    return out


def _match_header_footer(doc, idxs: list, sig_h: set, sig_f: set) -> tuple:
    """(fin de cabecera, inicio de pie) de páginas donde no hay repetición que detectar (un
    anexo en horizontal), buscando las líneas de cabecera y pie que ya se conocen. Se
    compara por líneas: los bloques cambian de forma al reescribir el número de página."""
    header = footer = None
    for i in idxs:
        h = doc[i].rect.height
        for y0, y1, n in _norm_lines(doc, i):
            if n in sig_h and y1 < h * 0.3:
                header = max(header or 0.0, y1)
            if n in sig_f and y0 > h * 0.5 and (len(n) >= 4 or y0 > h * 0.8):
                footer = min(footer if footer is not None else 1e9, y0)
    return header, footer


def _detect_header_footer(doc, idxs: list) -> tuple:
    """(fin de la cabecera, inicio del pie, pares/impares distintos) a partir de las
    páginas idxs (todas del mismo tamaño): textos cortos en la franja superior o
    inferior que se repiten en la misma posición en la mitad de las páginas."""
    header = footer = None
    if len(idxs) < 2:
        return header, footer, False, (set(), set())
    top_seen: dict = {}
    bot_seen: dict = {}
    for i in idxs:
        h = doc[i].rect.height
        for b in doc[i].get_text("blocks"):
            if b[6] != 0 or not b[4].strip() or (b[3] - b[1]) > h * 0.06:
                continue
            if b[3] < h * 0.14:
                top_seen.setdefault(round(b[1] / 4), []).append((i, b))
            elif b[1] > h * 0.86:
                bot_seen.setdefault(round(b[1] / 4), []).append((i, b))
    need = max(2, len(idxs) // 2)
    rep_top = [b for items in top_seen.values() if len({i for i, _ in items}) >= need for _, b in items]
    rep_bot = [b for items in bot_seen.values() if len({i for i, _ in items}) >= need for _, b in items]
    if rep_top:
        header = max(b[3] for b in rep_top)
    if rep_bot:
        footer = min(b[1] for b in rep_bot)
    parity = False
    if (header or footer) and len(idxs) >= 3:
        sigs = {}
        for i in idxs:
            bl = [b for b in doc[i].get_text("blocks") if b[6] == 0 and b[4].strip() and (
                (header and b[3] <= header + 2) or (footer and b[1] >= footer - 2))]
            sigs[i] = tuple(sorted((round(b[0] / 12), round(b[1] / 12)) for b in bl))
        odd = {s for k, (i, s) in enumerate(sigs.items()) if k % 2 == 0}
        even = {s for k, (i, s) in enumerate(sigs.items()) if k % 2 == 1}
        parity = len(odd) == 1 and len(even) == 1 and odd != even
    sig_h, sig_f = set(), set()
    for i in idxs:
        for y0, y1, n in _norm_lines(doc, i):
            if header and y1 <= header + 1:
                sig_h.add(n)
            if footer and y0 >= footer - 1:
                sig_f.add(n)
    return header, footer, parity, (sig_h, sig_f)


def _doc_geometry(doc) -> dict:
    """Márgenes del documento: el izquierdo se deduce del texto más a la izquierda
    de varias páginas, y se supone simétrico (así el margen derecho no depende de
    lo ancho que sea el texto de una página concreta). 'unit' es el margen
    inferior/superior que se respeta al repartir texto entre páginas. Cabecera y
    pie se detectan por tamaño de página (un anexo en horizontal tiene los suyos)."""
    first = doc[0].get_text("blocks")[:6] if doc.page_count else []
    key = (id(doc), doc.page_count, hash(tuple(round(v) for b in first for v in b[:4])))
    if key in _GEO_CACHE:
        return _GEO_CACHE[key]
    n = doc.page_count
    sample = list(range(n)) if n <= 20 else sorted({round(i * (n - 1) / 19) for i in range(20)})
    left = None
    for i in sample:
        w = doc[i].rect.width
        for b in doc[i].get_text("blocks"):
            if b[6] == 0 and b[4].strip() and b[0] < w * 0.25:
                left = b[0] if left is None else min(left, b[0])
    left = 56.0 if left is None else min(max(left, 8.0), 90.0)
    by_size: dict = {}
    for i in sample:
        by_size.setdefault(_size_key(doc[i].rect), []).append(i)
    classes, sigs = {}, []
    for k, idxs in by_size.items():
        h, f, p, sg = _detect_header_footer(doc, idxs)
        if h or f:
            classes[k] = {"header": h, "footer": f, "parity": p}
            sigs.append(sg)
    main = max(by_size, key=lambda k: len(by_size[k])) if by_size else (0, 0)
    if classes:                                   # otros tamaños (p. ej. un anexo en horizontal)
        sig_h = set().union(*(s[0] for s in sigs))
        sig_f = set().union(*(s[1] for s in sigs))
        for k, idxs in by_size.items():
            if k == main:
                continue
            mh, mf = _match_header_footer(doc, idxs, sig_h, sig_f)
            c = classes.get(k)
            if c is None:
                if mh or mf:
                    classes[k] = {"header": mh, "footer": mf, "parity": False}
            else:                                 # la repetición por bloques puede quedarse corta: se une
                hs = [x for x in (c["header"], mh) if x]
                fs = [x for x in (c["footer"], mf) if x]
                c["header"] = max(hs) if hs else None
                c["footer"] = min(fs) if fs else None
    geo = {"left": left, "unit": min(max(left, 36.0), 72.0), "classes": classes, "main": main,
           "parity": bool(classes.get(main, {}).get("parity")), "override": None}
    if len(_GEO_CACHE) > 8:
        _GEO_CACHE.clear()
    _GEO_CACHE[key] = geo
    return geo


def _hf(geo: dict, rect) -> tuple:
    """(fin de la cabecera, inicio del pie) de una página según su tamaño; None si no hay."""
    if geo.get("override") is not None:
        h, f, ref = geo["override"]
        k = rect.height / ref if ref else 1.0
        return (h * k if h else None), (f * k if f else None)
    c = geo["classes"].get(_size_key(rect))
    if c is not None:
        return c["header"], c["footer"]
    m = geo["classes"].get(geo["main"])
    if m and geo["main"][1]:
        k = rect.height / geo["main"][1]
        return (m["header"] * k if m["header"] else None), (m["footer"] * k if m["footer"] else None)
    return None, None


DEFAULT_HF = {"header_boxes": [], "footer_boxes": [], "repeat_header": True,
              "repeat_footer": True, "parity": False, "numbering": True, "background": True}


def _geo_with_settings(geo: dict, settings) -> dict:
    """Aplica los ajustes que dio el usuario (textos marcados como cabecera/pie).
    Con ajustes, mandan ellos y no la detección automática."""
    g = dict(geo)
    s = {**DEFAULT_HF, "parity": bool(geo.get("parity")), **(settings or {})}
    if settings is not None:
        g["override"] = (max((b[3] for b in s["header_boxes"]), default=None),
                         min((b[1] for b in s["footer_boxes"]), default=None),
                         s.get("ref_h") or geo["main"][1] or None)
    g["settings"] = s
    return g


def auto_header_footer(doc, page_idx: int = 0) -> tuple:
    """(fin de la cabecera, inicio del pie) detectados por repetición; None si no hay."""
    return _hf(_doc_geometry(doc), doc[page_idx].rect)
