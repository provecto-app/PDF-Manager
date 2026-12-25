# -*- coding: utf-8 -*-
"""Comprimir, aplanar y reparar."""
import os

import fitz

from i18n import tr

from .common import ToolError, _open, out_path

COMPRESS_LEVELS = {
    "low": ("Calidad alta (ahorra poco)", dict(dpi_threshold=300, dpi_target=220, quality=90)),
    "medium": ("Equilibrada (recomendada)", dict(dpi_threshold=200, dpi_target=150, quality=75)),
    "high": ("Máxima compresión (calidad menor)", dict(dpi_threshold=130, dpi_target=100, quality=55)),
}


def compress(path: str, level: str = "medium", password: str = "") -> dict:
    """Reduce el peso reescalando imágenes grandes, comprimiendo fuentes y limpiando objetos sin uso.
    Si el resultado no pesa menos que el original, no se guarda: {"ok": False, "reason": ...}."""
    before = os.path.getsize(path)
    doc = _open(path, password)
    try:
        params = COMPRESS_LEVELS[level][1]
        try:
            doc.rewrite_images(**params)
        except Exception:
            pass                                               # sin imágenes o formatos raros: se sigue con lo demás
        try:
            doc.subset_fonts()
        except Exception:
            pass
        dest = out_path(path, "_comprimido")
        doc.save(str(dest), garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, use_objstms=1)
    finally:
        doc.close()
    after = os.path.getsize(dest)
    if after >= before:
        dest.unlink(missing_ok=True)
        return {"ok": False, "before": before, "after": after,
                "reason": tr("El archivo ya estaba bien comprimido: no se ha podido reducir más.")}
    return {"ok": True, "out": str(dest), "before": before, "after": after}


# ── Aplanar ───────────────────────────────────────────────────────────────
def flatten(path: str, annots: bool = True, widgets: bool = True, password: str = "") -> dict:
    """Convierte anotaciones y campos de formulario en contenido fijo de la página."""
    doc = _open(path, password)
    try:
        n_ann = sum(len(list(doc[i].annots() or [])) for i in range(len(doc)))
        n_wid = sum(len(list(doc[i].widgets() or [])) for i in range(len(doc)))
        if not ((annots and n_ann) or (widgets and n_wid)):
            raise ToolError("No hay anotaciones ni campos de formulario que aplanar.")
        doc.bake(annots=annots, widgets=widgets)
        dest = out_path(path, "_aplanado")
        doc.save(str(dest), garbage=3, deflate=True)
    finally:
        doc.close()
    return {"out": str(dest), "annots": n_ann if annots else 0, "widgets": n_wid if widgets else 0}


# ── Reparar ───────────────────────────────────────────────────────────────
def repair(path: str, password: str = "") -> dict:
    """Reconstruye el PDF: PyMuPDF rehace la tabla de objetos si está dañada y se guarda limpio. Si falla, lo
    intenta con pikepdf. {"out", "was_damaged", "pages", "engine"}."""
    try:
        doc = fitz.open(path)
        if doc.needs_pass:
            if not password or not doc.authenticate(password):
                raise ToolError("Este PDF tiene contraseña: desbloquéalo antes de repararlo.")
        was = bool(getattr(doc, "is_repaired", False))
        n = len(doc)
        if n == 0:
            raise RuntimeError("sin páginas")
        dest = out_path(path, "_reparado")
        doc.save(str(dest), garbage=4, clean=True, deflate=True)
        doc.close()
        chk = fitz.open(str(dest))
        ok_pages = 0
        for i in range(len(chk)):
            try:
                chk[i].get_pixmap(matrix=fitz.Matrix(0.1, 0.1))
                ok_pages += 1
            except Exception:
                pass
        chk.close()
        return {"out": str(dest), "was_damaged": was, "pages": n, "readable": ok_pages, "engine": "PyMuPDF"}
    except ToolError:
        raise
    except Exception:
        pass
    try:
        import pikepdf
        dest = out_path(path, "_reparado")
        with pikepdf.open(path, password=password or "", attempt_recovery=True) as pdf:
            pdf.save(str(dest))
        chk = fitz.open(str(dest))
        n = len(chk)
        chk.close()
        return {"out": str(dest), "was_damaged": True, "pages": n, "readable": n, "engine": "pikepdf"}
    except Exception:
        raise ToolError("No se ha podido reparar: el archivo está demasiado dañado o no es un PDF.")
