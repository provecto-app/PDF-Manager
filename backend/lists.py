# -*- coding: utf-8 -*-
"""Añadir elementos a una lista y cuadros de texto."""
import os

from .common import fitz
from .fonts import _insert_text_with_fallback, _resolve_font, _rgb_tuple
from .geometry import _doc_geometry, _geo_with_settings
from .reflow import _atoms, _ensure_page, _limit, _page_top
from .replace import replace_paragraph_in_doc
from .numbering import _next_label, _renumber_siblings, _subtree_bottom


def insert_item_below(doc, page_idx: int, para: dict, text: str = "Novo elemento", settings=None) -> dict:
    """Inserta debajo de `para` un elemento con su mismo estilo y, si lo tenía,
    etiqueta siguiente (a) → b)) o viñeta copiada. Lo de abajo se desplaza y las
    etiquetas de la serie que seguían se renumeran. Devuelve {ok, page, y, pages}."""
    res = {"ok": False, "page": page_idx, "y": 0.0, "pages": [], "font_found": True, "family": ""}
    src = None
    try:
        pg = doc[page_idx]
        geo = _geo_with_settings(_doc_geometry(doc), settings)
        limit = _limit(geo, pg.rect)
        x0, y0, x1, y1 = para["bbox"]
        y1 = _subtree_bottom(doc, page_idx, para, limit)          # tras sus subniveles y viñetas
        pitch, offset = para["pitch"], para["origin_y"] - para["bbox"][1]
        below = [a[1] for a in _atoms(doc, page_idx) if a[4] == 0 and a[1] > y1 + 0.5]
        gap = min(max((min(below) - y1) if below else 0.8 * pitch, 4.0), 40.0)
        src = fitz.open()
        src.insert_pdf(doc, from_page=page_idx, to_page=page_idx)
        touched = {page_idx}
        target, anchor, y_top = page_idx, y1, y1 + gap
        if y_top + pitch > limit + 0.5:                   # no cabe aquí: va arriba de la página siguiente
            target = page_idx + 1
            _ensure_page(doc, target, geo, touched)
            y_top = _page_top(doc, target, geo)
            anchor = y_top - 0.5
        runs_src = para.get("runs") or []
        main = max(runs_src, key=lambda r: len(r["text"].strip())) if runs_src else None
        style = ({k: main[k] for k in ("font", "family", "bold", "italic", "size", "color")} if main else
                 {"font": para["font"], "family": None, "bold": None, "italic": None,
                  "size": para["size"], "color": para["color"]})
        syn = {"bbox": (x0, anchor, x1, anchor), "n_lines": 0, "pitch": pitch,
               "origin_y": y_top + offset, "size": para["size"], "font": para["font"],
               "color": para["color"], "x_first": para["x_first"], "x_cont": para["x_cont"],
               "body_x": para["body_x"], "align": para["align"], "label": None,
               "wrap_first": para["wrap_first"], "wrap_cont": para["wrap_cont"],
               "wrap_right": para.get("wrap_right", x1), "shift_x0": para["shift_x0"],
               "shift_x1": para["shift_x1"]}
        r = replace_paragraph_in_doc(doc, target, syn, text, para["size"], para["color"],
                                     settings=settings, runs=[{"text": text, **style}], insert_gap=gap)
        if not r["ok"]:
            return res
        touched.update(r["pages"])
        lab = para.get("label")
        if lab:
            span = lab["span"]
            new_label = _next_label(span["text"])
            if new_label:                                  # a) → b), 1.1. → 1.2.
                mf, _ff, b14 = _resolve_font(span["font"], None, None, None)
                _insert_text_with_fallback(doc[target], fitz.Point(span["bbox"][0], y_top + offset),
                                           new_label, span["size"], mf, _rgb_tuple(span["color"]), b14)
                # el propio elemento nuevo (una línea) no cuenta: se empieza tras él
                _renumber_siblings(doc, target, y_top + 0.9 * pitch, new_label, touched)
            else:                                          # viñeta: se copia tal cual (símbolo, no texto)
                dy = (y_top + offset) - para["origin_y"]
                box = fitz.Rect(span["bbox"])
                doc[target].show_pdf_page(box + (0, dy, 0, dy), src, 0, clip=box)
        res.update(ok=True, page=target, y=y_top, pages=sorted(touched),
                   font_found=r["font_found"], family=r["family"])
    except Exception:
        if os.environ.get("PDF_DEBUG"):
            import traceback
            traceback.print_exc()
    finally:
        if src is not None:
            src.close()
    return res


def add_text_box(doc, page_idx: int, x: float, y_top: float, runs: list, settings=None) -> dict:
    """Escribe texto libre en una página, con su esquina superior izquierda en (x, y_top).
    Se ajusta al margen derecho y no mueve nada del resto de la página."""
    runs = [r for r in runs if r["text"]]
    res = {"ok": False, "pages": [page_idx], "font_found": True, "family": ""}
    if not runs:
        return res
    pg = doc[page_idx]
    geo = _geo_with_settings(_doc_geometry(doc), settings)
    size = float(runs[0]["size"])
    right = max(pg.rect.width - geo["left"], x + 60)
    syn = {"bbox": (x, y_top, x, y_top), "n_lines": 0, "pitch": size * 1.2, "origin_y": y_top + size * 0.9,
           "size": size, "font": runs[0]["font"], "color": runs[0]["color"], "x_first": x, "x_cont": x,
           "body_x": x, "align": "left", "label": None, "wrap_first": right - x, "wrap_cont": right - x,
           "wrap_right": right, "shift_x0": 0.0, "shift_x1": pg.rect.width}
    r = replace_paragraph_in_doc(doc, page_idx, syn, "".join(r_["text"] for r_ in runs), size,
                                 runs[0]["color"], settings=settings, runs=runs, shift=False)
    res.update(ok=r["ok"], font_found=r["font_found"], family=r["family"])
    return res
