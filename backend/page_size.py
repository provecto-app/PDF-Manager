# -*- coding: utf-8 -*-
"""Tamaño de página, márgenes y varias páginas por hoja, con su vista previa."""
from .common import HAS_FITZ, _out_path, fitz

MM_TO_PT = 72.0 / 25.4

PAGE_SIZES_MM: dict[str, tuple[float, float]] = {
    "A3": (297.0, 420.0),
    "A4": (210.0, 297.0),
    "A5": (148.0, 210.0),
    "Carta (Letter)": (215.9, 279.4),
    "Legal": (215.9, 355.6),
}


def _target_size_pt(size_name: str, custom_w_mm: float | None,
                    custom_h_mm: float | None) -> tuple[float, float]:
    if size_name == "Personalizado" and custom_w_mm and custom_h_mm:
        return custom_w_mm * MM_TO_PT, custom_h_mm * MM_TO_PT
    w_mm, h_mm = PAGE_SIZES_MM.get(size_name, (210.0, 297.0))
    return w_mm * MM_TO_PT, h_mm * MM_TO_PT


def _resize_page_into(out_doc, doc, page_idx: int, tw: float, th: float, fit_mode: str):
    pg = doc[page_idx]
    new_page = out_doc.new_page(width=tw, height=th)
    if fit_mode == "center":
        ow, oh = pg.rect.width, pg.rect.height
        x0, y0 = (tw - ow) / 2.0, (th - oh) / 2.0
        rect = fitz.Rect(x0, y0, x0 + ow, y0 + oh)
    else:
        rect = new_page.rect
    new_page.show_pdf_page(rect, doc, page_idx)


def _apply_margins_to_page(pg, top_mm: float, bottom_mm: float,
                           left_mm: float, right_mm: float) -> bool:
    # Los márgenes se piden tal como se ve la página. Si está girada, el borde de arriba que se ve es otro en el papel.
    for _ in range((pg.rotation % 360) // 90):
        top_mm, right_mm, bottom_mm, left_mm = right_mm, bottom_mm, left_mm, top_mm
    # Se parte de lo visible (CropBox), no de la hoja entera: si no, reaparecería lo que se había recortado.
    mb, cb = pg.mediabox, pg.cropbox
    y0, y1 = mb.y0 + mb.y1 - cb.y1, mb.y0 + mb.y1 - cb.y0          # PyMuPDF da el CropBox con la Y hacia abajo
    new_rect = fitz.Rect(
        cb.x0 - left_mm * MM_TO_PT,
        y0 - bottom_mm * MM_TO_PT,
        cb.x1 + right_mm * MM_TO_PT,
        y1 + top_mm * MM_TO_PT,
    )
    if new_rect.width < 10 or new_rect.height < 10:
        return False
    pg.set_mediabox(new_rect)
    return True


def _fit_cell(pw: float, ph: float, cw: float, ch: float,
              auto_rotate: bool) -> tuple[float, bool]:
    """(escala, girar90) para meter una página pw×ph en una celda cw×ch.
    Solo gira si así se aprovecha claramente más la celda (>1 %)."""
    s0 = min(cw / pw, ch / ph)
    if auto_rotate:
        s1 = min(cw / ph, ch / pw)
        if s1 > s0 * 1.01:
            return s1, True
    return s0, False


def _nup_sheet_into(out_doc, doc, start: int, cols: int, rows: int,
                    tw: float, th: float, gap: float, auto_rotate: bool = True) -> None:
    total = len(doc)
    cell_w = (tw - gap * (cols + 1)) / cols
    cell_h = (th - gap * (rows + 1)) / rows
    new_page = out_doc.new_page(width=tw, height=th)
    for i in range(cols * rows):
        src_idx = start + i
        if src_idx >= total:
            break
        col, row = i % cols, i // cols
        cx0 = gap + col * (cell_w + gap)
        cy0 = gap + row * (cell_h + gap)
        pr = doc[src_idx].rect
        scale, rot = _fit_cell(pr.width, pr.height, cell_w, cell_h, auto_rotate)
        dw, dh = (pr.height * scale, pr.width * scale) if rot else (pr.width * scale, pr.height * scale)
        dx = cx0 + (cell_w - dw) / 2.0
        dy = cy0 + (cell_h - dh) / 2.0
        new_page.show_pdf_page(fitz.Rect(dx, dy, dx + dw, dy + dh), doc, src_idx,
                               rotate=90 if rot else 0)


_AUTO_GAP_MM = 3.0
_MIN_CELL_PT = 20.0


def _max_gap_pt(tw: float, th: float, cols: int, rows: int) -> float:
    """Mayor espacio posible sin que las celdas queden por debajo de un mínimo."""
    return max(0.0, min((tw - cols * _MIN_CELL_PT) / (cols + 1),
                        (th - rows * _MIN_CELL_PT) / (rows + 1)))


def _auto_gap_pt(tw: float, th: float, cols: int, rows: int) -> float:
    """Espacio 'ideal' de 3 mm que se sacrifica (hasta 0) cuando la cuadrícula
    es tan densa que el hueco se comería más de un 8 % de la hoja."""
    return max(0.0, min(_AUTO_GAP_MM * MM_TO_PT,
                        0.08 * tw / (cols + 1), 0.08 * th / (rows + 1),
                        _max_gap_pt(tw, th, cols, rows)))


def _resolve_gap_pt(tw: float, th: float, cols: int, rows: int,
                    gap_mm: float | None) -> float:
    """gap_mm=None → automático; si no, el valor pedido, recortado solo lo
    imprescindible para que las celdas sigan existiendo."""
    if gap_mm is None:
        return _auto_gap_pt(tw, th, cols, rows)
    return min(gap_mm * MM_TO_PT, _max_gap_pt(tw, th, cols, rows))


def _oriented(tw: float, th: float, orientation: str) -> tuple[float, float]:
    short, long_ = sorted((tw, th))
    return (long_, short) if orientation == "landscape" else (short, long_)


def _nup_layout(doc, cols: int, rows: int, size_name: str, custom_w_mm: float | None,
                custom_h_mm: float | None, gap_mm: float | None,
                orientation: str = "auto",
                auto_rotate: bool = True) -> tuple[float, float, float, str]:
    """(ancho, alto, espacio, orientación elegida) de la hoja de salida.
    'auto' escoge la orientación en la que las páginas salen más grandes
    (con el giro por página en cuenta) y, a igualdad, la que gira menos."""
    base_w, base_h = _target_size_pt(size_name, custom_w_mm, custom_h_mm)
    rects = [doc[i].rect for i in range(min(len(doc), 60))]

    def layout(o: str):
        tw, th = _oriented(base_w, base_h, o)
        gap = _resolve_gap_pt(tw, th, cols, rows, gap_mm)
        return tw, th, gap, (tw - gap * (cols + 1)) / cols, (th - gap * (rows + 1)) / rows

    if orientation in ("portrait", "landscape"):
        chosen = orientation
    else:
        def score(o: str) -> tuple[float, int]:
            *_, cw, ch = layout(o)
            total, turned = 0.0, 0
            for r in rects:
                if r.width > 0 and r.height > 0:
                    s, rot = _fit_cell(r.width, r.height, cw, ch, auto_rotate)
                    total += s
                    turned += rot
            return total, turned
        (sp, rp), (sl, rl) = score("portrait"), score("landscape")
        better = sl > sp * 1.001
        tie = abs(sl - sp) <= sp * 0.001
        chosen = "landscape" if better or (tie and rl < rp) else "portrait"
    tw, th, gap, *_ = layout(chosen)
    return tw, th, gap, chosen


def nup_resolved_orientation(path: str, cols: int, rows: int, size_name: str = "A4",
                             custom_w_mm: float | None = None, custom_h_mm: float | None = None,
                             gap_mm: float | None = None, orientation: str = "auto",
                             auto_rotate: bool = True) -> str:
    """'portrait' o 'landscape': la orientación con la que saldría el N-Up."""
    if not HAS_FITZ:
        return "portrait"
    try:
        doc = fitz.open(path)
        o = _nup_layout(doc, max(1, int(cols)), max(1, int(rows)), size_name,
                        custom_w_mm, custom_h_mm, gap_mm, orientation, auto_rotate)[3]
        doc.close()
        return o
    except Exception:
        return "portrait"


def auto_gap_mm(size_name: str, custom_w_mm: float | None, custom_h_mm: float | None,
                cols: int, rows: int, orientation: str = "portrait") -> float:
    tw, th = _oriented(*_target_size_pt(size_name, custom_w_mm, custom_h_mm), orientation)
    return _auto_gap_pt(tw, th, max(1, int(cols)), max(1, int(rows))) / MM_TO_PT


def resize_pdf(path: str, size_name: str, fit_mode: str,
                custom_w_mm: float | None = None,
                custom_h_mm: float | None = None) -> str | None:
    """Cambia el tamaño de página de todo el documento.
    fit_mode: 'scale' escala el contenido para llenar la nueva hoja;
    'center' mantiene el tamaño original del contenido y lo centra."""
    if not HAS_FITZ:
        return None
    try:
        tw, th = _target_size_pt(size_name, custom_w_mm, custom_h_mm)
        doc = fitz.open(path)
        out_doc = fitz.open()
        for i in range(len(doc)):
            _resize_page_into(out_doc, doc, i, tw, th, fit_mode)
        safe_name = size_name.split()[0] if size_name != "Personalizado" else "custom"
        out_path = _out_path(path, f"_{safe_name}")
        out_doc.save(str(out_path), deflate=True, garbage=4)
        out_doc.close()
        doc.close()
        return str(out_path)
    except Exception:
        return None


def adjust_margins_pdf(path: str, top_mm: float, bottom_mm: float,
                        left_mm: float, right_mm: float) -> str | None:
    """Cambia los márgenes de cada página. Valores positivos añaden margen
    (espacio en blanco) en ese borde; valores negativos recortan ese borde
    (el contenido fuera de la nueva caja de página deja de verse/imprimirse)."""
    if not HAS_FITZ:
        return None
    try:
        doc = fitz.open(path)
        for pg in doc:
            _apply_margins_to_page(pg, top_mm, bottom_mm, left_mm, right_mm)
        out_path = _out_path(path, "_margenes")
        doc.save(str(out_path), deflate=True, garbage=4)
        doc.close()
        return str(out_path)
    except Exception:
        return None


def n_up_pdf(path: str, cols: int, rows: int, size_name: str = "A4",
             custom_w_mm: float | None = None, custom_h_mm: float | None = None,
             gap_mm: float | None = None, orientation: str = "auto",
             auto_rotate: bool = True) -> str | None:
    """Combina varias páginas originales en cada hoja de salida (p.ej. 2x2 =
    4 páginas por hoja), cada una escalada para caber en su celda manteniendo
    proporción, en el orden original (izq→der, arriba→abajo).
    orientation: 'auto' | 'portrait' | 'landscape' (de la hoja de salida).
    auto_rotate: gira 90° las páginas que así llenan mejor su celda."""
    if not HAS_FITZ:
        return None
    try:
        cols, rows = max(1, int(cols)), max(1, int(rows))
        per_sheet = cols * rows
        doc = fitz.open(path)
        tw, th, gap, _ = _nup_layout(doc, cols, rows, size_name, custom_w_mm,
                                     custom_h_mm, gap_mm, orientation, auto_rotate)
        out_doc = fitz.open()
        for start in range(0, len(doc), per_sheet):
            _nup_sheet_into(out_doc, doc, start, cols, rows, tw, th, gap, auto_rotate)
        out_path = _out_path(path, f"_{per_sheet}up")
        out_doc.save(str(out_path), deflate=True, garbage=4)
        out_doc.close()
        doc.close()
        return str(out_path)
    except Exception:
        return None


# ── VISTA PREVIA (en memoria, sin escribir nada a disco) ─────────────────
def _page_png(page, max_w: int, max_h: int, scale: float = 2.0) -> bytes:
    r = page.rect
    z = min(max_w / r.width, max_h / r.height) * scale
    return page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False).tobytes("png")


def preview_resize_png(path: str, page_idx: int, size_name: str, fit_mode: str,
                       custom_w_mm: float | None = None, custom_h_mm: float | None = None,
                       max_w: int = 420, max_h: int = 520) -> bytes | None:
    if not HAS_FITZ:
        return None
    try:
        tw, th = _target_size_pt(size_name, custom_w_mm, custom_h_mm)
        doc = fitz.open(path)
        out_doc = fitz.open()
        _resize_page_into(out_doc, doc, page_idx, tw, th, fit_mode)
        png = _page_png(out_doc[0], max_w, max_h)
        out_doc.close()
        doc.close()
        return png
    except Exception:
        return None


def preview_margins_png(path: str, page_idx: int, top_mm: float, bottom_mm: float,
                        left_mm: float, right_mm: float,
                        max_w: int = 420, max_h: int = 520) -> bytes | None:
    if not HAS_FITZ:
        return None
    try:
        doc = fitz.open(path)
        one = fitz.open()
        one.insert_pdf(doc, from_page=page_idx, to_page=page_idx)
        _apply_margins_to_page(one[0], top_mm, bottom_mm, left_mm, right_mm)
        png = _page_png(one[0], max_w, max_h)
        one.close()
        doc.close()
        return png
    except Exception:
        return None


def preview_nup_png(path: str, sheet_idx: int, cols: int, rows: int,
                    size_name: str = "A4", custom_w_mm: float | None = None,
                    custom_h_mm: float | None = None, gap_mm: float | None = None,
                    orientation: str = "auto", auto_rotate: bool = True,
                    max_w: int = 420, max_h: int = 520) -> bytes | None:
    if not HAS_FITZ:
        return None
    try:
        cols, rows = max(1, int(cols)), max(1, int(rows))
        doc = fitz.open(path)
        tw, th, gap, _ = _nup_layout(doc, cols, rows, size_name, custom_w_mm,
                                     custom_h_mm, gap_mm, orientation, auto_rotate)
        out_doc = fitz.open()
        _nup_sheet_into(out_doc, doc, sheet_idx * cols * rows, cols, rows, tw, th, gap,
                        auto_rotate)
        png = _page_png(out_doc[0], max_w, max_h)
        out_doc.close()
        doc.close()
        return png
    except Exception:
        return None
