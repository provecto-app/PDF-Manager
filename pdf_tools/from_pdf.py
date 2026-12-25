# -*- coding: utf-8 -*-
"""Convertir desde PDF: imágenes, texto, HTML y Word."""
import html
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import fitz

from . import common
from .common import ToolError, _open, _unique, is_locked, out_path
from .stamps import parse_pages
from .office import office_engines

PDF_EXPORT_FORMATS = ("Imágenes (PNG)", "Imágenes (JPG)", "Texto (.txt)", "HTML", "Word (.docx)")


def pdf_to_images(path: str, fmt: str = "png", dpi: int = 150, pages: str = "", password: str = "") -> dict:
    """Una imagen por página elegida. fmt: 'png' (con transparencia donde la hubiera) o 'jpg'."""
    from PIL import Image
    fmt = fmt.lower()
    ext = "jpg" if fmt in ("jpg", "jpeg") else "png"
    doc = _open(path, password)
    try:
        idx = parse_pages(pages, len(doc))
        if not idx:
            raise ToolError("Esas páginas no existen en este documento.")
        zoom = max(dpi, 36) / 72.0
        stem = Path(path).stem
        common.DOWNLOADS.mkdir(exist_ok=True)
        files = []
        for i in idx:
            pix = doc[i].get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=(ext == "png"))
            img = Image.frombytes("RGBA" if pix.alpha else "RGB", (pix.width, pix.height), pix.samples)
            dest = _unique(common.DOWNLOADS / f"{stem}_pagina_{i + 1}.{ext}")
            if ext == "jpg":
                img.convert("RGB").save(dest, "JPEG", quality=92)
            else:
                img.save(dest, "PNG")
            files.append(str(dest))
        return {"files": files, "n": len(files)}
    finally:
        doc.close()


def pdf_to_text(path: str, pages: str = "", password: str = "") -> dict:
    """Todo el texto ya reconocido, en un .txt (salto de página real entre páginas). Si el PDF es un escaneo sin
    OCR previo, no habrá texto que sacar: hay que pasarlo antes por OCR."""
    doc = _open(path, password)
    try:
        idx = parse_pages(pages, len(doc))
        if not idx:
            raise ToolError("Esas páginas no existen en este documento.")
        parts = [doc[i].get_text().strip() for i in idx]
        text = "\n\f\n".join(parts)
        if not text.strip():
            raise ToolError("Este PDF no tiene texto reconocible (parece un escaneo): pásalo antes por OCR.")
        dest = out_path(path, "", ext=".txt")
        dest.write_text(text, encoding="utf-8")
        return {"out": str(dest), "n": len(idx)}
    finally:
        doc.close()


def pdf_to_html(path: str, pages: str = "", password: str = "") -> dict:
    """Una página HTML con el texto de cada página posicionado como en el PDF (estilos en línea)."""
    doc = _open(path, password)
    try:
        idx = parse_pages(pages, len(doc))
        if not idx:
            raise ToolError("Esas páginas no existen en este documento.")
        parts = [f'<section style="position:relative;page-break-after:always;">{doc[i].get_text("html")}</section>'
                 for i in idx]
        full = ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\"><title>" + html.escape(Path(path).stem) +
                "</title></head><body>\n" + "\n".join(parts) + "\n</body></html>")
        dest = out_path(path, "", ext=".html")
        dest.write_text(full, encoding="utf-8")
        return {"out": str(dest), "n": len(idx)}
    finally:
        doc.close()


def _draw_table_guides(doc) -> int:
    """Para el texto que tiene pinta de tabla pero no tiene líneas dibujadas (columnas alineadas, nada más), añade
    unas líneas finas en los bordes de fila y columna detectados por `layout_tools`, para que al convertir a Word
    se reconozca como una tabla real en vez de como texto con tabulaciones. Solo se usa en una copia de trabajo
    que luego se descarta: no toca el PDF del usuario. Devuelve cuántas tablas ha marcado."""
    import statistics
    import layout_tools as lt
    n = 0
    for page in doc:
        words = [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]
        if not words:
            continue
        try:
            blocks = lt.analyze(words)
        except Exception:
            continue
        for b in blocks:
            if b.kind != "table" or len(b.rows) < 2 or len(b.rows[0]) < 2 or not b.ordered:
                continue
            lines = lt.group_lines([(w[0], w[1], w[2], w[3], w[4]) for w in b.ordered])
            if len(lines) < 2:
                continue
            segs = [s for ln in lines for s in lt.split_segments(ln)]
            if not segs:
                continue
            med_h = statistics.median(s.h for s in segs)
            col_cuts = lt._cuts(segs, lambda s: s.x0, lambda s: s.x1, 0.6 * med_h)
            if not col_cuts:
                continue
            x0, x1 = b.bbox[0] - 3, b.bbox[2] + 3
            col_bounds = [x0] + col_cuts + [x1]
            row_ys = sorted((ln.y0, ln.y1) for ln in lines)
            row_bounds = [row_ys[0][0] - 3]
            for (_, py1), (ny0, _) in zip(row_ys, row_ys[1:]):
                row_bounds.append((py1 + ny0) / 2)
            row_bounds.append(row_ys[-1][1] + 3)
            for y in row_bounds:
                page.draw_line(fitz.Point(x0, y), fitz.Point(x1, y), width=0.4)
            for x in col_bounds:
                page.draw_line(fitz.Point(x, row_bounds[0]), fitz.Point(x, row_bounds[-1]), width=0.4)
            n += 1
    return n


_BULLET_RE = re.compile(r"^\s*([•·▪◦➢➤►●○■□])\s+(\S.*)$")
_NUMBER_RE = re.compile(r"^\s*(\(?\d{1,3}[.)]|\(?[a-zA-Z][.)])\s+(\S.*)$")


def _strip_leading(para, marker_len_in_text: int):
    """Quita los primeros `marker_len_in_text` caracteres del texto del párrafo (la viñeta/número y los espacios
    que la separan del texto), tocando solo el primer `run` para no perder el formato del resto."""
    left = marker_len_in_text
    for run in para.runs:
        if left <= 0:
            break
        if len(run.text) <= left:
            left -= len(run.text)
            run.text = ""
        else:
            run.text = run.text[left:]
            left = 0


def _improve_word_docx(path: str):
    """Repasa el .docx recién creado: el tabulador inicial que usa pdf2docx para simular una sangría pasa a ser
    una sangría de primera línea de verdad, y las líneas que empiezan por viñeta o número pasan a una lista con
    estilo de Word (para que se puedan añadir o quitar puntos y se numeren solas)."""
    try:
        from docx import Document
        from docx.shared import Pt
    except Exception:
        return
    try:
        doc = Document(path)
    except Exception:
        return
    changed = False
    for para in doc.paragraphs:
        text = para.text
        if not text.strip() or not para.runs:
            continue
        if text.startswith("\t") and text.count("\t") == 1:
            _strip_leading(para, 1)
            para.paragraph_format.first_line_indent = Pt(28)
            changed = True
            continue
        m = _BULLET_RE.match(text) or _NUMBER_RE.match(text)
        if not m:
            continue
        _strip_leading(para, len(text) - len(m.group(2)))
        style_name = "List Bullet" if m.re is _BULLET_RE else "List Number"
        try:
            para.style = doc.styles[style_name]
            para.paragraph_format.left_indent = None
            para.paragraph_format.first_line_indent = None
        except KeyError:
            pass
        changed = True
    if changed:
        doc.save(path)


def pdf_to_word(path: str, password: str = "") -> str:
    """PDF a Word (.docx). Usa pdf2docx (una librería que va sola, sin ningún programa externo); si no estuviera
    disponible, recurre a LibreOffice si lo hay instalado. Antes de convertir, añade líneas-guía a las tablas sin
    rejilla que se detectan solo por columnas, y al final ajusta sangrías y listas. Sale editable, pero no es una
    copia exacta: la maquetación compleja puede no coincidir del todo con el original."""
    if is_locked(path):
        raise ToolError("Este PDF tiene contraseña: desbloquéalo primero (en Proteger).")
    dest = out_path(path, "", ext=".docx")
    src_for_conversion = path
    guide_copy = None
    try:
        work = fitz.open(path)
        try:
            if _draw_table_guides(work):
                guide_copy = Path(tempfile.mkdtemp(prefix="pdfm_lodoc_")) / "guia.pdf"
                work.save(str(guide_copy))
                src_for_conversion = str(guide_copy)
        finally:
            work.close()
    except Exception:
        pass
    try:
        import logging
        from pdf2docx import Converter
        root = logging.getLogger()                    # pdf2docx usa logging.info(...) sobre el logger raíz
        prev_level = root.level
        root.setLevel(logging.ERROR)
        try:
            cv = Converter(src_for_conversion)
            try:
                cv.convert(str(dest))
            finally:
                cv.close()
        finally:
            root.setLevel(prev_level)
        if dest.exists() and dest.stat().st_size > 0:
            _improve_word_docx(str(dest))
            return str(dest)
    except ImportError:
        pass
    except Exception:
        dest.unlink(missing_ok=True)
    finally:
        if guide_copy:
            shutil.rmtree(guide_copy.parent, ignore_errors=True)
    eng = office_engines()
    if not eng.get("libreoffice"):
        raise ToolError("No se ha podido convertir este PDF a Word.")
    tmp = tempfile.mkdtemp(prefix="pdfm_lo_")
    try:
        subprocess.run([eng["libreoffice"], "--headless", "--norestore", "--convert-to", "docx", "--outdir", tmp,
                        str(Path(path).resolve())], capture_output=True, timeout=240,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        made = Path(tmp) / (Path(path).stem + ".docx")
        if not made.exists():
            raise ToolError("No se ha podido convertir este PDF a Word.")
        shutil.move(str(made), str(dest))
        return str(dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def convert_from_pdf(path: str, fmt: str, dpi: int = 150, pages: str = "", password: str = "") -> dict:
    """Despacha según el formato elegido (uno de PDF_EXPORT_FORMATS). Devuelve siempre {"files": [...], "n": N}."""
    if fmt == "Imágenes (PNG)":
        return pdf_to_images(path, "png", dpi, pages, password)
    if fmt == "Imágenes (JPG)":
        return pdf_to_images(path, "jpg", dpi, pages, password)
    if fmt == "Texto (.txt)":
        r = pdf_to_text(path, pages, password)
        return {"files": [r["out"]], "n": r["n"]}
    if fmt == "HTML":
        r = pdf_to_html(path, pages, password)
        return {"files": [r["out"]], "n": r["n"]}
    if fmt == "Word (.docx)":
        return {"files": [pdf_to_word(path, password)], "n": 1}
    raise ToolError("No sé exportar a «{fmt}».", fmt=fmt)
