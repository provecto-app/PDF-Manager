# -*- coding: utf-8 -*-
"""Documento abierto en el editor: abrir, dibujar, girar, deshacer y guardar."""
from .common import HAS_FITZ, _out_path, fitz


def open_edit_session(path: str):
    """Abre el PDF para una sesión de edición en memoria (varios cambios
    sin tocar disco hasta que se guarde). Devuelve el fitz.Document o None."""
    if not HAS_FITZ:
        return None
    try:
        return fitz.open(path)
    except Exception:
        return None


def render_doc_page_png(doc, page_idx: int, zoom: float = 1.6, annots: bool = True) -> bytes | None:
    """Renderiza una página de un documento YA ABIERTO (refleja ediciones
    en memoria aún no guardadas). zoom es el factor punto-PDF -> píxel."""
    try:
        pg = doc[page_idx]
        mat = fitz.Matrix(zoom, zoom)
        pix = pg.get_pixmap(matrix=mat, annots=annots)
        return pix.tobytes("png")
    except Exception:
        return None


def rotate_pages(doc, idxs: list, delta: int) -> bool:
    """Gira páginas (múltiplos de 90°) con la marca estándar /Rotate: el contenido no se toca."""
    try:
        for i in idxs:
            pg = doc[i]
            pg.set_rotation((pg.rotation + int(delta)) % 360)
        return True
    except Exception:
        return False


def snapshot_doc_bytes(doc) -> bytes | None:
    """Captura el estado actual (en memoria) de una sesión de edición, para
    poder volver a él con 'deshacer'."""
    if not HAS_FITZ or doc is None:
        return None
    try:
        # Sin garbage: limpiar renumera los objetos del documento vivo y PyMuPDF guarda xref de fuentes
        return doc.tobytes(deflate=True)
    except Exception:
        return None


def doc_from_bytes(data: bytes):
    """Reabre una sesión de edición a partir de una foto tomada con
    snapshot_doc_bytes (deshacer/rehacer)."""
    if not HAS_FITZ or not data:
        return None
    try:
        return fitz.open(stream=data, filetype="pdf")
    except Exception:
        return None


def save_edit_session(doc, original_path: str, suffix: str = "_editado") -> str | None:
    """Guarda los cambios acumulados de la sesión en un PDF nuevo en
    Descargas. No cierra el documento (la sesión puede seguir editando)."""
    try:
        out_path = _out_path(original_path, suffix)
        try:
            # Cada edición incrusta la fuente que usa: se reducen a los caracteres usados, en una
            # copia (la sesión puede seguir editando). Un PDF editado pasa de MB a unos KB.
            tmp = fitz.open("pdf", doc.tobytes())
            try:
                tmp.subset_fonts()
                tmp.save(str(out_path), deflate=True, garbage=4)
            finally:
                tmp.close()
        except Exception:
            doc.save(str(out_path), deflate=True, garbage=4)
        return str(out_path)
    except Exception:
        return None
