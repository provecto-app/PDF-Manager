# -*- coding: utf-8 -*-
"""Mover lo que hay debajo al cambiar un texto: desplazar, añadir páginas y renumerarlas."""
import difflib
import os
import re

from .common import fitz
from .fonts import _insert_text_with_fallback, _resolve_font, _rgb_tuple
from .paragraphs import get_page_paragraphs
from .geometry import _hf, _size_key

_PAGENUM_RE = re.compile(
    r"^(\s*(?:p[^\W\d_]g(?:ina|\.)?|pp?\.|page|folha|hoja|seite|[A-Z]{2,5})?\s*[-–—]?\s*)(\d{1,4})"
    r"(\s*[-–—]?\s*(?:(?:de|of|sur|von|di|/)\s*(\d{1,4}))?\s*)$", re.I)


def _band_lines(page, header, footer) -> list:
    """Líneas de la cabecera y del pie de una página, con su texto completo."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        for ln in b["lines"]:
            spans = [s for s in ln["spans"] if s.get("text") is not None]
            text = "".join(s["text"] for s in spans).replace("\xa0", " ").replace("\xad", "-")
            if not text.strip():
                continue
            y0, y1 = ln["bbox"][1], ln["bbox"][3]
            if (header and y1 <= header + 2) or (footer and y0 >= footer - 2):
                out.append({"text": text, "bbox": ln["bbox"], "span": spans[0], "spans": spans})
    return out


def find_page_numbers(doc, page_idx: int, header, footer) -> list[str]:
    """Textos de la cabecera/pie que parecen una numeración de página (Pág. 2, - 3 -, 2 de 5…)."""
    try:
        return [ln["text"].strip() for ln in _band_lines(doc[page_idx], header, footer)
                if _PAGENUM_RE.match(ln["text"])]
    except Exception:
        return []


def _rewrite_line(page, line: dict, new_text: str):
    """Cambia el texto de una línea conservando el estilo de cada fragmento (una negrita
    en el número, un tamaño distinto…): solo se tocan los caracteres que cambian y los
    fragmentos siguientes se desplazan lo justo. La línea mantiene su borde de
    alineación (derecha, centro o izquierda)."""
    spans = line["spans"]
    def norm(x: str) -> str:
        return x.replace("\xa0", " ").replace("\xad", "-")

    old_full = norm("".join(s["text"] for s in spans))
    chars = [list(norm(s["text"])) for s in spans]
    offs, o = [], 0
    for s in spans:
        offs.append(o)
        o += len(s["text"])
    for tag, i1, i2, j1, j2 in reversed(difflib.SequenceMatcher(None, old_full, new_text,
                                                                autojunk=False).get_opcodes()):
        if tag == "equal":
            continue
        pos = i1 if tag != "insert" else max(i1 - 1, 0)       # inserción: en el fragmento anterior
        k = max((idx for idx in range(len(spans)) if offs[idx] <= pos), default=0)
        lo = i1 - offs[k] if tag != "insert" else i1 - offs[k]
        hi = min(i2 - offs[k], len(chars[k]))
        chars[k][lo:hi] = list(new_text[j1:j2])
        for kk in range(k + 1, len(spans)):                   # dígitos repartidos en varios fragmentos
            if offs[kk] < i2:
                end = min(i2 - offs[kk], len(chars[kk]))
                del chars[kk][0:end]
    new_spans = ["".join(c) for c in chars]

    x0, y0, x1, y1 = line["bbox"]
    page.add_redact_annot(fitz.Rect(x0, y0, x1, y1) + (0.3, 0.3, -0.3, -0.3), fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    fonts, deltas = [], []
    for s, newt in zip(spans, new_spans):
        mf, _fam, b14 = _resolve_font(s.get("font", ""), None, None, None)
        main = fitz.Font(fontfile=mf) if mf else fitz.Font(b14)
        size = float(s["size"])
        deltas.append(main.text_length(newt, fontsize=size)
                      - main.text_length(norm(s["text"]), fontsize=size))
        fonts.append((mf, b14))
    cx, pw = (x0 + x1) / 2, page.rect.width
    total = sum(deltas)
    base = -total / 2 if abs(cx - pw / 2) < 8 else (-total if cx > pw * 0.6 else 0.0)
    cum = 0.0
    for s, newt, (mf, b14), dlt in zip(spans, new_spans, fonts, deltas):
        if newt.strip():
            _insert_text_with_fallback(page, fitz.Point(s["bbox"][0] + base + cum, s["origin"][1]), newt,
                                       float(s["size"]), mf, _rgb_tuple(s.get("color", 0)), b14)
        cum += dlt


def _renumber_page(doc, pno: int, src_idx: int, geo: dict):
    """En la página nueva pno (copia de src_idx), sube el número de página."""
    delta = pno - src_idx
    header, footer = _hf(geo, doc[src_idx].rect)
    for ln in _band_lines(doc[src_idx], header, footer):
        m = _PAGENUM_RE.match(ln["text"])
        if m:
            _rewrite_line(doc[pno], ln, f"{m.group(1)}{int(m.group(2)) + delta}{m.group(3)}")


def _update_totals(doc, geo: dict, added: int, touched: set):
    """Con «Pág. 2 de 5» o «CMP 1/4», el total sube en todas las páginas al añadir páginas."""
    for i in range(doc.page_count):
        header, footer = _hf(geo, doc[i].rect)
        for ln in _band_lines(doc[i], header, footer):
            m = _PAGENUM_RE.match(ln["text"])
            if m and m.group(4):
                tail = re.sub(r"\d{1,4}(?=\s*$)", str(int(m.group(4)) + added), m.group(3).rstrip()) + \
                    m.group(3)[len(m.group(3).rstrip()):]
                _rewrite_line(doc[i], ln, f"{m.group(1)}{m.group(2)}{tail}")
                touched.add(i)


def _limit(geo: dict, rect) -> float:
    """Hasta dónde llega el cuerpo de la página: sin invadir margen inferior ni pie."""
    limit = rect.height - geo["unit"]
    footer = _hf(geo, rect)[1]
    if footer:
        limit = min(limit, footer - 4)
    return max(limit, geo["unit"] + 20)


def _atoms(doc, pno: int) -> list:
    """Unidades que no se parten al repartir una página: párrafos (los bloques de
    PyMuPDF a veces juntan varios) e imágenes. Cada una es (x0, y0, x1, y1, tipo)."""
    out = [(*p["bbox"], 0) for p in get_page_paragraphs(doc, pno)]
    out += [(b[0], b[1], b[2], b[3], 1) for b in doc[pno].get_text("blocks") if b[6] == 1]
    return out


def _move_overlays(page, y_from: float, y_to: float, sx0: float, sx1: float, dy: float):
    """Mueve dy los campos de formulario, anotaciones y enlaces que hay en esa franja:
    no son contenido de la página y no viajan con el resto."""
    def inside(r):
        return r.y0 >= y_from - 1 and r.y1 <= y_to + 1 and r.x0 >= sx0 - 1 and r.x1 <= sx1 + 1
    try:
        for w in list(page.widgets() or []):
            if inside(w.rect):
                w.rect = fitz.Rect(w.rect.x0, w.rect.y0 + dy, w.rect.x1, w.rect.y1 + dy)
                w.update()
        for a in list(page.annots() or []):
            if inside(a.rect):
                a.set_rect(fitz.Rect(a.rect.x0, a.rect.y0 + dy, a.rect.x1, a.rect.y1 + dy))
        for lk in page.get_links():
            r = fitz.Rect(lk["from"])
            if inside(r):
                lk["from"] = fitz.Rect(r.x0, r.y0 + dy, r.x1, r.y1 + dy)
                page.update_link(lk)
    except Exception:
        if os.environ.get("PDF_DEBUG"):
            import traceback
            traceback.print_exc()


def _shift_down(doc, pno: int, y_from: float, sx0: float, sx1: float, delta: float,
                geo: dict, touched: set, depth: int = 0):
    """Desplaza `delta` puntos lo que hay en la página pno entre y_from y su margen
    inferior (texto, imágenes y dibujos). Con delta > 0, lo que ya no cabe pasa
    al principio de la página siguiente, que a su vez se desplaza (en cascada,
    creando páginas si hace falta). El pie de página no se toca."""
    pg = doc[pno]
    page_h = pg.rect.height
    limit = _limit(geo, pg.rect)
    if y_from >= limit or depth > 60:
        return
    touched.add(pno)
    blocks = sorted((b for b in _atoms(doc, pno)
                     if b[1] >= y_from - 1 and b[1] < limit and b[0] >= sx0 - 1 and b[2] <= sx1 + 1),
                    key=lambda b: b[1])
    split_y = None
    if delta > 0:
        room = limit - geo["unit"]
        for b in blocks:
            if b[3] + delta > limit and (b[3] - b[1]) <= room:   # uno más alto que la página no se mueve
                split_y = max(b[1] - 0.5, y_from)
                break
    src = fitz.open()
    src.insert_pdf(doc, from_page=pno, to_page=pno)
    try:
        pg.add_redact_annot(fitz.Rect(sx0, y_from, sx1, limit), fill=False)
        pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS,
                            graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED)
        keep_to = limit if split_y is None else split_y
        if keep_to > y_from + 0.5:
            pg.show_pdf_page(fitz.Rect(sx0, y_from + delta, sx1, keep_to + delta), src, 0,
                             clip=fitz.Rect(sx0, y_from, sx1, keep_to))
            _move_overlays(doc[pno], y_from, keep_to, sx0, sx1, delta)
        if split_y is not None:
            over = [b for b in blocks if b[1] >= split_y - 1]
            first = blocks.index(over[0])
            above = blocks[first - 1][3] if first > 0 else y_from       # hueco con lo anterior
            gap = min(max(blocks[first][1] - above, 4.0), 40.0)
            height = min(max(b[3] for b in over), page_h) - split_y + gap   # con el hueco entre párrafos
            _push_top(doc, pno + 1, src, fitz.Rect(sx0, split_y, sx1, limit), height, geo, touched, depth + 1)
    finally:
        src.close()


def _bump_page_numbers(doc, pno: int, delta: int, geo: dict):
    """Suma delta al número de página que lleve la cabecera o el pie de la página pno."""
    header, footer = _hf(geo, doc[pno].rect)
    for ln in _band_lines(doc[pno], header, footer):
        m = _PAGENUM_RE.match(ln["text"])
        if m:
            _rewrite_line(doc[pno], ln, f"{m.group(1)}{int(m.group(2)) + delta}{m.group(3)}")


def _ensure_page(doc, pno: int, geo: dict, touched: set | None = None):
    """Deja lista la página pno para recibir texto del final de la anterior. Si no
    existe, la crea al final; si existe pero es de otro tamaño (un anexo en
    horizontal), inserta una nueva delante, del tamaño de la anterior. La página
    nueva copia la cabecera y el pie de otra según los ajustes (la anterior, o la
    de dos antes si pares e impares son distintos) y sube el número de página; si
    se insertó en medio, las siguientes también suben."""
    prev = doc[pno - 1].rect
    in_middle = pno < doc.page_count
    if in_middle:
        cur = doc[pno].rect
        if abs(cur.width - prev.width) < 2 and abs(cur.height - prev.height) < 2:
            return
    s = geo["settings"]
    doc.new_page(pno if in_middle else -1, width=prev.width, height=prev.height)
    if touched is not None:
        touched.add(pno)
    src_idx = pno - 2 if s["parity"] and pno - 2 >= 0 else pno - 1
    src_idx = src_idx if _size_key(doc[src_idx].rect) == _size_key(prev) else pno - 1
    header, footer = _hf(geo, prev)
    bands = []
    if header and s["repeat_header"]:
        bands.append(fitz.Rect(0, 0, prev.width, header + 2))
    if footer and s["repeat_footer"] and footer < prev.height - 4:
        bands.append(fitz.Rect(0, footer - 2, prev.width, prev.height))
    if bands:
        src = fitz.open()
        try:
            src.insert_pdf(doc, from_page=src_idx, to_page=src_idx)
            for band in bands:
                doc[pno].show_pdf_page(band, src, 0, clip=band)
        finally:
            src.close()
        if s["numbering"]:
            _renumber_page(doc, pno, src_idx, geo)
    if in_middle and s["numbering"]:
        for p in range(pno + 1, doc.page_count):
            _bump_page_numbers(doc, p, 1, geo)
            if touched is not None:
                touched.add(p)


def _page_top(doc, pno: int, geo: dict) -> float:
    """Dónde empieza el cuerpo de una página: su texto más alto bajo la cabecera."""
    pg = doc[pno]
    header = _hf(geo, pg.rect)[0]
    floor = header - 2 if header else 0.0
    limit = _limit(geo, pg.rect)
    tops = [b[1] for b in _atoms(doc, pno) if b[4] == 0 and floor <= b[1] < limit]
    return min(tops) if tops else max(geo["unit"], (header or 0) + 4)


def _push_top(doc, pno: int, src, clip, height: float, geo: dict, touched: set, depth: int):
    """Coloca la región `clip` de `src` al principio de la página pno, bajando
    antes lo que ya hubiera ahí."""
    _ensure_page(doc, pno, geo, touched)
    top = _page_top(doc, pno, geo)
    _shift_down(doc, pno, top, 0, doc[pno].rect.width, height, geo, touched, depth)
    # Hay que volver a pedir la página: tras modificar el documento, las anteriores quedan huérfanas.
    doc[pno].show_pdf_page(fitz.Rect(clip.x0, top, clip.x1, top + clip.height), src, 0, clip=clip)
    touched.add(pno)


def _layout_runs(runs: list[dict], width_of, first_w: float, cont_w: float) -> list[dict]:
    """Reparte los tramos de texto en líneas. Cada línea es
    {"els": [("w", [(texto, estilo, ancho)…], ancho) | ("s", estilo, ancho)…],
     "width": ancho natural, "hard": termina en salto de línea o es la última}."""
    tokens: list[tuple] = []
    word: list[tuple] = []

    def flush():
        if word:
            tokens.append(("w", list(word)))
            word.clear()

    for r in runs:
        st = {k: r[k] for k in ("font", "family", "bold", "italic", "size", "color")}
        for part in re.split(r"( |\n)", r["text"]):
            if part == "":
                continue
            if part == " ":
                flush()
                tokens.append(("s", st))
            elif part == "\n":
                flush()
                tokens.append(("nl", st))
            else:
                word.append((part, st))
    flush()

    lines: list[dict] = []
    cur = {"els": [], "width": 0.0}
    pending_space = None

    def end_line(hard: bool):
        nonlocal cur, pending_space
        cur["hard"] = hard
        lines.append(cur)
        cur = {"els": [], "width": 0.0}
        pending_space = None

    for tk in tokens:
        max_w = first_w if not lines else cont_w
        if tk[0] == "nl":
            end_line(True)
        elif tk[0] == "s":
            if cur["els"]:
                pending_space = ("s", tk[1], width_of(" ", tk[1]))
        else:
            segs = [(t, st, width_of(t, st)) for t, st in tk[1]]
            w = sum(s[2] for s in segs)
            sp_w = pending_space[2] if pending_space else 0.0
            if cur["els"] and cur["width"] + sp_w + w > max_w:
                end_line(False)
                max_w = cont_w
                sp_w = 0.0
            if w > max_w and not cur["els"]:          # palabra más ancha que la línea: se parte
                text = "".join(s[0] for s in segs)
                st = segs[0][1]
                chunk = ""
                for ch in text:
                    if width_of(chunk + ch, st) > max_w and chunk:
                        cw = width_of(chunk, st)
                        cur["els"].append(("w", [(chunk, st, cw)], cw))
                        cur["width"] = cw
                        end_line(False)
                        chunk = ""
                    chunk += ch
                segs = [(chunk, st, width_of(chunk, st))]
                w = segs[0][2]
            if pending_space and cur["els"] and sp_w:
                cur["els"].append(pending_space)
                cur["width"] += sp_w
            pending_space = None
            cur["els"].append(("w", segs, w))
            cur["width"] += w
    if cur["els"] or not lines:
        end_line(True)
    elif lines:
        lines[-1]["hard"] = True
    return [ln for ln in lines if ln["els"] or ln["hard"]]
