# -*- coding: utf-8 -*-
"""Insertar y eliminar páginas dentro del editor."""
import os

from .common import fitz
from .geometry import _doc_geometry, _geo_with_settings, _hf, _size_key, auto_header_footer
from .reflow import _bump_page_numbers, _renumber_page, _update_totals

BLANK_HF = {"header_boxes": [], "footer_boxes": [], "repeat_header": False, "repeat_footer": False,
            "numbering": False, "background": False}


def page_background(doc, idx: int) -> dict | None:
    """Fondo de página completa que se repite en el documento: {"images": [xref…], "fill": (r, g, b) o None}.
    Cuenta como fondo una imagen que cubre casi toda la página y es LA MISMA en otra página (si cada página tiene su
    propia imagen es un escaneo, no un fondo), o un rectángulo de color que llena la página. None si no hay."""
    try:
        page = doc[idx]
        r = page.rect
        area = max(r.width * r.height, 1.0)
        others = [i for i in range(len(doc)) if i != idx][:8]
        images = []
        for info in page.get_image_info(xrefs=True):
            x = info.get("xref") or 0
            b = fitz.Rect(info["bbox"]) & r
            if x and b.width * b.height >= 0.8 * area:
                if any(x in {im[0] for im in doc[o].get_images()} for o in others):
                    images.append(x)
        fill = None
        for d in page.get_drawings():
            rc = fitz.Rect(d["rect"]) & r
            if d.get("fill") and rc.width * rc.height >= 0.95 * area and not d.get("color"):
                if any(any(fitz.Rect(e["rect"]).get_area() >= 0.95 * area and e.get("fill") == d["fill"]
                           for e in doc[o].get_drawings()) for o in others[:3]):
                    fill = tuple(d["fill"])
                break
        if images or fill:
            return {"images": images, "fill": fill}
    except Exception:
        pass
    return None


def has_header_footer(doc, at: int, settings=None) -> bool:
    """¿Hay cabecera o pie que copiar a una página nueva en la posición `at`? (detectados o marcados por el usuario)"""
    try:
        if settings is not None:
            return bool(settings.get("header_boxes") or settings.get("footer_boxes"))
        ref = max(0, min(at - 1 if at > 0 else 0, doc.page_count - 1))
        h, f = auto_header_footer(doc, ref)
        return bool(h or f or page_background(doc, ref))
    except Exception:
        return False


def preview_inserted_page(doc, at: int, settings=None, width: int = 260) -> bytes | None:
    """PNG de cómo quedaría la página nueva en la posición `at` con esos ajustes (se prueba en una copia)."""
    try:
        tmp = fitz.open(stream=doc.tobytes(), filetype="pdf")
        res = insert_page(tmp, at, settings=settings)
        if not res.get("ok"):
            tmp.close()
            return None
        pg = tmp[min(at, tmp.page_count - 1)]
        z = width / max(pg.rect.width, 1.0)
        png = pg.get_pixmap(matrix=fitz.Matrix(z, z)).tobytes("png")
        tmp.close()
        return png
    except Exception:
        return None


def insert_pdf_pages(doc, at: int, path: str) -> dict:
    """Inserta todas las páginas de otro PDF en la posición `at`."""
    res = {"ok": False, "count": 0}
    try:
        src = fitz.open(path)
        if src.needs_pass:
            src.close()
            return res
        n = src.page_count
        doc.insert_pdf(src, start_at=max(0, min(at, doc.page_count)))
        src.close()
        res.update(ok=True, count=n)
    except Exception:
        pass
    return res


def insert_page(doc, at: int, settings=None) -> dict:
    """Añade una página en la posición `at` (0 = al principio, page_count = al final), del
    tamaño de la vecina. Copia la cabecera y el pie según los ajustes (iguales, o de la de
    dos antes si pares e impares difieren), pone su número de página y renumera las
    siguientes, incluidos los totales («de 5»)."""
    n = doc.page_count
    at = max(0, min(at, n))
    res = {"ok": False, "pages": [], "page": at}
    try:
        geo = _geo_with_settings(_doc_geometry(doc), settings)
        s = geo["settings"]
        ref_idx = at - 1 if at > 0 else 0
        ref = fitz.Rect(doc[ref_idx].rect)
        touched = {at}
        doc.new_page(at if at < n else -1, width=ref.width, height=ref.height)
        if s.get("background", True):                              # el fondo de página completa también se repite
            bg = page_background(doc, ref_idx if ref_idx != at else min(at + 1, doc.page_count - 1))
            if bg:
                newp = doc[at]
                if bg["fill"]:
                    newp.draw_rect(newp.rect, color=None, fill=bg["fill"], overlay=False)
                for x in bg["images"]:
                    newp.insert_image(newp.rect, xref=x, overlay=False)
        if at > 0:
            src_idx = at - 2 if s["parity"] and at - 2 >= 0 and _size_key(doc[at - 2].rect) == _size_key(ref) \
                else at - 1
        else:
            src_idx = 1 if doc.page_count > 1 else None
        if src_idx is not None:
            header, footer = _hf(geo, ref)
            bands = []
            if header and s["repeat_header"]:
                bands.append(fitz.Rect(0, 0, ref.width, header + 2))
            if footer and s["repeat_footer"] and footer < ref.height - 4:
                bands.append(fitz.Rect(0, footer - 2, ref.width, ref.height))
            if bands:
                src = fitz.open()
                try:
                    src.insert_pdf(doc, from_page=src_idx, to_page=src_idx)
                    for band in bands:
                        doc[at].show_pdf_page(band, src, 0, clip=band)
                finally:
                    src.close()
                if s["numbering"] and src_idx < at:
                    _renumber_page(doc, at, src_idx, geo)
        if s["numbering"]:
            for p in range(at + 1, doc.page_count):
                _bump_page_numbers(doc, p, 1, geo)
                touched.add(p)
            _update_totals(doc, geo, 1, touched)
        res.update(ok=True, pages=sorted(touched))
    except Exception:
        if os.environ.get("PDF_DEBUG"):
            import traceback
            traceback.print_exc()
    return res


def delete_pages(doc, indices: list, settings=None) -> dict:
    """Borra páginas (por posición, desde 0). Las siguientes bajan su número de página y
    los totales («de 5») se corrigen. No se puede borrar todo el documento."""
    res = {"ok": False, "pages": [], "removed": 0}
    idx = sorted({i for i in indices if 0 <= i < doc.page_count}, reverse=True)
    if not idx or len(idx) >= doc.page_count:
        return res
    try:
        geo = _geo_with_settings(_doc_geometry(doc), settings)
        numbering = geo["settings"]["numbering"]
        for i in idx:
            doc.delete_page(i)
        touched = set()
        if numbering:
            # la página que ahora está en new_pos era la old_pos; baja tantos números como
            # páginas borradas hubiera antes de ella
            kept = [o for o in range(doc.page_count + len(idx)) if o not in set(idx)]
            for new_pos, old_pos in enumerate(kept):
                before = sum(1 for i in idx if i < old_pos)
                if before:
                    _bump_page_numbers(doc, new_pos, -before, geo)
                    touched.add(new_pos)
            _update_totals(doc, geo, -len(idx), touched)
        res.update(ok=True, pages=sorted(touched), removed=len(idx))
    except Exception:
        if os.environ.get("PDF_DEBUG"):
            import traceback
            traceback.print_exc()
    return res
