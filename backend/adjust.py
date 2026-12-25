# -*- coding: utf-8 -*-
"""Ajuste de imagen: brillo, contraste, saturación y blanco y negro."""
import io

from .common import HAS_FITZ, HAS_PIL, Image, ImageEnhance, _out_path, fitz


def get_adjusted_page_image(path: str, page_idx: int, brillo: float,
                             contraste: float, saturacion: float,
                             bw: bool, zoom: float = 1.3):
    """Devuelve una PIL.Image con los ajustes aplicados a una página,
    para previsualización en la UI."""
    if not (HAS_FITZ and HAS_PIL):
        return None
    try:
        doc = fitz.open(path)
        pg = doc[page_idx]
        mat = fitz.Matrix(zoom, zoom)
        pix = pg.get_pixmap(matrix=mat, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        doc.close()
        img = ImageEnhance.Brightness(img).enhance(1.0 + brillo)
        img = ImageEnhance.Contrast(img).enhance(contraste)
        if bw:
            img = img.convert("L").convert("RGB")
        else:
            img = ImageEnhance.Color(img).enhance(saturacion)
        return img
    except Exception:
        return None


def apply_adjustment_to_pdf(path: str, brillo: float, contraste: float,
                             saturacion: float, bw: bool,
                             pages: list[int] | None = None,
                             dpi: int = 150) -> str | None:
    """
    Aplica el ajuste a 'pages' (None = todas) y reinserta cada página como
    imagen. Las páginas no incluidas en 'pages' se copian sin modificar.
    Devuelve la ruta del PDF resultante.
    """
    if not (HAS_FITZ and HAS_PIL):
        return None
    try:
        zoom = dpi / 72.0
        mat = fitz.Matrix(zoom, zoom)
        doc = fitz.open(path)
        total = len(doc)
        target = set(pages) if pages is not None else set(range(total))
        out_doc = fitz.open()
        for pn in range(total):
            if pn not in target:                   # tal cual: con su texto, sus enlaces y su calidad
                out_doc.insert_pdf(doc, from_page=pn, to_page=pn)
                continue
            pg = doc[pn]
            pix = pg.get_pixmap(matrix=mat, alpha=False)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            img = ImageEnhance.Brightness(img).enhance(1.0 + brillo)
            img = ImageEnhance.Contrast(img).enhance(contraste)
            if bw:
                img = img.convert("L").convert("RGB")
            else:
                img = ImageEnhance.Color(img).enhance(saturacion)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85)
            buf.seek(0)
            new_page = out_doc.new_page(width=pg.rect.width, height=pg.rect.height)
            new_page.insert_image(new_page.rect, stream=buf.read())
        out_path = _out_path(path, "_bw" if bw else "_ajuste")
        out_doc.save(str(out_path), deflate=True, garbage=4)
        out_doc.close()
        doc.close()
        return str(out_path)
    except Exception:
        return None
