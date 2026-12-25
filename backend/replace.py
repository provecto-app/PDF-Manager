# -*- coding: utf-8 -*-
"""Cambiar el texto de un párrafo o buscar y reemplazar en todo el documento."""
import os

from .common import HAS_FITZ, fitz
from .session import save_edit_session
from .fonts import _IGNORED_CHARS, _SYMBOL_FONT_FILE, _insert_text_with_fallback, _resolve_font, _rgb_tuple
from .paragraphs import get_page_paragraphs
from .geometry import _doc_geometry, _geo_with_settings
from .reflow import _atoms, _ensure_page, _layout_runs, _limit, _page_top, _shift_down, _update_totals
from .numbering import _renumber_after_delete


def find_replace_in_pdf(path: str, buscar: str, reemplazar: str) -> str | None:
    """Busca 'buscar' y lo sustituye por 'reemplazar' con el mismo motor que el editor (conserva fuente, tamaño y
    color). Devuelve la ruta del PDF nuevo o None si no aparece; si algo falla, lanza la excepción."""
    if not HAS_FITZ or not buscar.strip():
        return None
    doc = fitz.open(path)
    try:
        if doc.needs_pass:
            raise ValueError("El PDF tiene contraseña")
        if not replace_text_in_doc(doc, buscar, reemplazar)["count"]:
            return None
        return save_edit_session(doc, path, "_reemplazado")
    finally:
        doc.close()


def render_text_free_clip(doc, page_idx: int, rect: tuple, zoom: float) -> bytes | None:
    """PNG de una zona de la página SIN su texto (con el fondo, dibujos e imágenes intactos). Sirve para tapar el texto
    original mientras se edita, sin pintar un recuadro: el editor se ve directamente sobre el fondo real de la página."""
    try:
        tmp = fitz.open()
        tmp.insert_pdf(doc, from_page=page_idx, to_page=page_idx)
        pg = tmp[0]
        r = fitz.Rect(rect) & pg.rect
        if r.is_empty:
            tmp.close()
            return None
        pg.add_redact_annot(r, fill=False)
        pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                            text=fitz.PDF_REDACT_TEXT_REMOVE)
        png = pg.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=r).tobytes("png")
        tmp.close()
        return png
    except Exception:
        return None


def _replace_in_runs(runs: list, pattern, repl: str) -> tuple:
    """Sustituye en los tramos de estilo: el texto nuevo lleva el estilo del primer carácter reemplazado, y lo que no
    se toca conserva el suyo. Devuelve (tramos nuevos, nº de sustituciones)."""
    full = "".join(r["text"] for r in runs)
    matches = [m for m in pattern.finditer(full) if m.end() > m.start()]
    if not matches:
        return runs, 0
    bounds, pos = [], 0
    for r in runs:
        bounds.append((pos, pos + len(r["text"])))
        pos += len(r["text"])
    out: list = []

    def emit(i: int, text: str):
        if text:
            if out and all(out[-1][k] == runs[i][k] for k in runs[i] if k != "text"):
                out[-1]["text"] += text
            else:
                out.append({**runs[i], "text": text})

    mi, cursor = 0, 0
    while cursor < len(full):
        if mi < len(matches) and cursor == matches[mi].start():
            m = matches[mi]
            style_i = next((i for i, (a, b2) in enumerate(bounds) if a <= m.start() < b2), len(runs) - 1)
            emit(style_i, repl)
            cursor = m.end()
            mi += 1
            continue
        stop = matches[mi].start() if mi < len(matches) else len(full)
        i = next(i for i, (a, b2) in enumerate(bounds) if a <= cursor < b2)
        end = min(stop, bounds[i][1])
        emit(i, full[cursor:end])
        cursor = end
    return out, len(matches)


def replace_text_in_doc(doc, search: str, replacement: str, settings=None, manual: bool = False,
                        case: bool = False, before=None, ask_pages=None) -> dict:
    """Busca y reemplaza en todo el documento conservando fuente, tamaño y color de cada tramo, y recolocando el
    párrafo (justificación, líneas que cambian, cabecera y pie) como cualquier edición. `before()` se llama una vez, justo
    antes del primer cambio (para poder deshacer). `ask_pages(page, para, runs)` puede devolver False para cancelar si
    el cambio añadiría páginas. Devuelve {"count", "pages", "cancelled"}."""
    import re as _re
    res = {"count": 0, "pages": set(), "cancelled": False}
    if not search:
        return res
    pattern = _re.compile(_re.escape(search), 0 if case else _re.IGNORECASE)
    done = set()
    called = False
    p = 0
    while p < len(doc):
        for _ in range(400):
            target = None
            for para in get_page_paragraphs(doc, p, manual=manual):
                key = (p, para["text"])
                if key in done or not pattern.search(para["text"]):
                    continue
                target = para
                break
            if target is None:
                break
            runs = target.get("runs") or [{"text": target["text"], "font": target["font"], "family": None,
                                           "bold": False, "italic": False, "size": target["size"],
                                           "color": target["color"]}]
            new_runs, n = _replace_in_runs([dict(r) for r in runs], pattern, replacement)
            if n == 0:
                done.add((p, target["text"]))
                continue
            new_text = "".join(r["text"] for r in new_runs)
            if ask_pages is not None and ask_pages(p, target, new_runs) is False:
                res["cancelled"] = True
                return res
            if before is not None and not called:
                before()
                called = True
            r = replace_paragraph_in_doc(doc, p, target, new_text, target["size"], target["color"], settings=settings,
                                         runs=new_runs, shift=not manual)
            done.add((p, new_text))
            if r.get("ok"):
                res["count"] += n
                res["pages"].update(r.get("pages") or [p])
            else:
                done.add((p, target["text"]))
        p += 1
    return res


def replace_paragraph_in_doc(doc, page_idx: int, para: dict, new_text: str, size: float,
                             color, family=None, bold=None, italic=None, settings=None,
                             runs=None, shift: bool = True, insert_gap: float = 0.0) -> dict:
    """Reescribe un párrafo ajustándolo al margen, con el estilo de cada tramo de
    texto (runs: [{text, font, family, bold, italic, size, color}]); sin runs, todo el
    texto lleva el estilo dado. Mantiene la etiqueta de lista, la sangría y la
    justificación. Si cambia el número de líneas, lo de debajo se desplaza esa
    altura y lo que no cabe pasa a la página siguiente. Devuelve
    {ok, font_found, family, pages, delta} (pages = páginas modificadas)."""
    res = {"ok": False, "font_found": True, "family": "", "pages": [], "delta": 0.0}
    try:
        pg = doc[page_idx]
        geo = _geo_with_settings(_doc_geometry(doc), settings)
        pages_before = doc.page_count
        limit = _limit(geo, pg.rect)
        x0, y0, x1, y1 = para["bbox"]
        pitch, k = para["pitch"], para["n_lines"]
        if runs is None:
            runs = [{"text": new_text, "font": para.get("font", ""), "family": family, "bold": bold,
                     "italic": italic, "size": size, "color": color}]
        runs = [r for r in runs if r["text"]]
        for r in runs:
            r["color"] = int(r["color"]) & 0xFFFFFF

        fcache: dict = {}

        def font_of(st: dict):
            key = (st["font"], st.get("family"), st.get("bold"), st.get("italic"))
            if key not in fcache:
                mf, ff, b14 = _resolve_font(st["font"], st.get("family"), st.get("bold"), st.get("italic"))
                fcache[key] = (mf, ff, b14, fitz.Font(fontfile=mf) if mf else fitz.Font(b14))
                if not mf and ff:
                    res["font_found"], res["family"] = False, ff
                elif mf and res["font_found"]:
                    res["family"] = ff
            return fcache[key]

        symbols = fitz.Font(fontfile=str(_SYMBOL_FONT_FILE)) if _SYMBOL_FONT_FILE.is_file() else None

        def width_of(s: str, st: dict) -> float:
            main = font_of(st)[3]
            return sum((symbols if symbols and c.strip() and not main.has_glyph(ord(c))
                        and symbols.has_glyph(ord(c)) else main).text_length(c, fontsize=st["size"])
                       for c in s if c not in _IGNORED_CHARS)

        def put(page, x: float, baseline: float, text: str, st: dict):
            if text.strip() or text == " ":
                mf, _ff, b14, _m = font_of(st)
                _insert_text_with_fallback(page, fitz.Point(x, baseline), text, st["size"], mf,
                                           _rgb_tuple(st["color"]), b14)

        lines = _layout_runs(runs, width_of, para["wrap_first"], para["wrap_cont"]) if runs else []
        max_size = max((r["size"] for r in runs), default=para["size"])
        new_pitch = pitch * max_size / para["size"]      # el interlineado crece con el tamaño
        # Líneas que caben en esta página; las demás pasan a la siguiente.
        n_fit = len(lines)
        if shift and para["origin_y"] <= limit:
            for i in range(len(lines)):
                if para["origin_y"] + i * new_pitch > limit:
                    n_fit = i
                    break
        delta = n_fit * new_pitch - k * pitch + (insert_gap if lines else 0.0)
        if shift and not lines and k:         # párrafo borrado: sube también el hueco que lo separaba
            nxt = [a[1] for a in _atoms(doc, page_idx) if a[4] == 0 and a[1] > y1 + 0.5]
            delta -= min(max(min(nxt) - y1, 4.0), 40.0) if nxt else 0.0
        if not shift:
            delta = 0.0                       # texto libre: no mueve nada
        res["delta"] = delta
        touched = {page_idx}

        # Con etiqueta o viñeta («h)», «•») solo se borra el cuerpo: así se conservan tal cual,
        # con su fuente (las viñetas suelen ser de la fuente Symbol). Si se vacía el párrafo, todo.
        keep_label = bool(para.get("label")) and bool(lines)
        left = para["body_x"] - 0.5 if keep_label else x0
        if y1 - y0 > 1.0:                     # un párrafo nuevo no tiene nada que borrar
            pg.add_redact_annot(fitz.Rect(left, y0, x1, y1) + (0.3, 0.3, -0.3, -0.3), fill=False)
            pg.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        if shift and abs(delta) > 0.01:
            _shift_down(doc, page_idx, y1 + 0.5, para["shift_x0"], para["shift_x1"], delta, geo, touched)

        centre = (x0 + x1) / 2
        justify = para["align"] == "justify"

        def draw(page, line: dict, baseline: float, first: bool):
            left = para["x_first"] if first else para["x_cont"]
            if para["align"] == "center":
                left = centre - line["width"] / 2
            if justify and not line["hard"]:
                spaces = sum(1 for e in line["els"] if e[0] == "s")
                extra = (para["wrap_right"] - left - line["width"]) / spaces if spaces else 0.0
                x = left
                for e in line["els"]:
                    if e[0] == "s":
                        put(page, x, baseline, " ", e[1])
                        x += e[2] + max(extra, 0.0)
                    else:
                        for text, st, w in e[1]:
                            put(page, x, baseline, text, st)
                            x += w
                return
            x, buf, buf_st = left, "", None
            for e in line["els"]:
                segs = [(" ", e[1], e[2])] if e[0] == "s" else e[1]
                for text, st, w in segs:
                    if buf_st is not None and st != buf_st:
                        put(page, x, baseline, buf, buf_st)
                        x += sum(width_of(c, buf_st) for c in buf)
                        buf = ""
                    buf_st = st
                    buf += text
            if buf:
                put(page, x, baseline, buf.rstrip() if buf.strip() else buf, buf_st)

        pg = doc[page_idx]                    # las páginas previas pueden haber quedado huérfanas
        for i, line in enumerate(lines[:n_fit]):
            draw(pg, line, para["origin_y"] + i * new_pitch, i == 0)
        extra_lines = lines[n_fit:]
        if extra_lines:
            nxt = page_idx + 1
            _ensure_page(doc, nxt, geo, touched)
            top = _page_top(doc, nxt, geo)
            below = [a[1] for a in _atoms(doc, page_idx) if a[4] == 0 and a[1] > y1 + 0.5]
            gap = min(max((min(below) - y1) if below else 0.7 * pitch, 4.0), 40.0)   # hueco tras el párrafo
            _shift_down(doc, nxt, top, 0, doc[nxt].rect.width, len(extra_lines) * new_pitch + gap,
                        geo, touched)
            for j, line in enumerate(extra_lines):
                draw(doc[nxt], line, top + (para["origin_y"] - y0) + j * new_pitch, False)
            touched.add(nxt)
        if shift and not lines and para.get("label"):        # se borró un elemento de lista: renumera
            _renumber_after_delete(doc, page_idx, y0 - 3, para["label"]["text"], touched)
        added = doc.page_count - pages_before
        if added and geo["settings"]["numbering"]:
            _update_totals(doc, geo, added, touched)
        res["pages"] = sorted(touched)
        res["ok"] = True
    except Exception:
        if os.environ.get("PDF_DEBUG"):
            import traceback
            traceback.print_exc()
        res["ok"] = False
    return res


def paragraph_edit_adds_pages(doc, page_idx: int, para: dict, new_text: str, size: float,
                              color, family=None, bold=None, italic=None, runs=None) -> int:
    """Cuántas páginas nuevas crearía esta edición (se prueba en una copia)."""
    try:
        tmp = fitz.open("pdf", doc.tobytes())
        try:
            before = tmp.page_count
            replace_paragraph_in_doc(tmp, page_idx, para, new_text, size, color, family, bold, italic,
                                     runs=[dict(r) for r in runs] if runs else None)
            return tmp.page_count - before
        finally:
            tmp.close()
    except Exception:
        return 0
