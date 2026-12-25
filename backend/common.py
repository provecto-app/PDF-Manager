# -*- coding: utf-8 -*-
"""Lo que comparten los demás módulos: carpeta de resultados, rutas, lectura de PDF y miniaturas."""
import io
import sys
from pathlib import Path

from pypdf import PdfReader

import userdirs

try:
    import fitz  # PyMuPDF
    HAS_FITZ = True
except ImportError:
    HAS_FITZ = False

try:
    from PIL import Image, ImageEnhance  # noqa: F401
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

DOWNLOADS = userdirs.downloads_dir()
DOWNLOADS.mkdir(parents=True, exist_ok=True)

# Paleta categórica: colores claramente distinguibles entre sí (no solo
# tonos tierra de la marca) para identificar de un vistazo de qué PDF viene
# cada página al mezclar varios archivos en Organize.
FILE_COLORS = [
    "#C08258",  # cobre (acento de marca)
    "#5B8DEF",  # azul
    "#E0607E",  # rosa
    "#6FCF97",  # verde
    "#BB86FC",  # lila
    "#F2C94C",  # amarillo
    "#56CCF2",  # cian
    "#EB5757",  # rojo coral
    "#9B51E0",  # violeta
    "#27AE97",  # verde azulado
    "#F2994A",  # naranja
    "#828BDB",  # azul grisáceo
]


def resource_path(relative: str) -> str:
    """Ruta correcta tanto en .py como en .exe (PyInstaller)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent))
    return str(base / relative)


def label_for(fi: int, pi: int) -> str:
    return f"{chr(65 + fi)}{pi + 1}"


def safe_page_count(path: str) -> int:
    """Número de páginas; 0 si no se puede abrir (dañado sin remedio o con contraseña de apertura)."""
    try:
        return len(PdfReader(path).pages)
    except Exception:
        pass
    try:                                    # PyMuPDF abre PDF dañados que pypdf rechaza (así se pueden reparar)
        with fitz.open(path) as doc:
            return 0 if doc.needs_pass else len(doc)
    except Exception:
        return 0


def _reader(path: str) -> PdfReader:
    """Lector de pypdf; si el archivo está dañado y pypdf no puede con él, lo recompone antes PyMuPDF."""
    try:
        reader = PdfReader(path)
        len(reader.pages)
        return reader
    except Exception:
        with fitz.open(path) as doc:
            if doc.needs_pass or not len(doc):
                raise
            return PdfReader(io.BytesIO(doc.tobytes(garbage=3)))


def _out_path(src: str, suffix: str) -> Path:
    """Dónde se guarda un resultado: en Descargas y sin pisar ningún archivo que ya exista."""
    return userdirs.unique_path(DOWNLOADS / f"{Path(src).stem}{suffix}.pdf")


_thumb_cache: dict = {}


def get_page_thumbnail_png(file_path: str, page_idx: int, rotation: int = 0,
                            width: int = 160) -> bytes | None:
    """Devuelve los bytes PNG de la miniatura de una página (para QPixmap)."""
    if not HAS_FITZ:
        return None
    try:
        mtime = Path(file_path).stat().st_mtime_ns
    except OSError:
        mtime = 0
    key = (file_path, mtime, page_idx, rotation, width)
    if key in _thumb_cache:
        return _thumb_cache[key]
    try:
        doc = fitz.open(file_path)
        pg = doc[page_idx]
        rect = pg.rect
        base_w = rect.height if rotation in (90, 270) else rect.width
        scale = width / base_w if base_w > 0 else 1
        mat = fitz.Matrix(scale, scale).prerotate(rotation)
        pix = pg.get_pixmap(matrix=mat)
        png_bytes = pix.tobytes("png")
        _thumb_cache[key] = png_bytes
        doc.close()
        return png_bytes
    except Exception:
        return None
