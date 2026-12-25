# -*- coding: utf-8 -*-
"""Convertir a PDF: imágenes, texto, Markdown, HTML y otros formatos."""
import html
import re
import shutil
import tempfile
from pathlib import Path

import fitz

from . import common
from .common import ToolError, _unique, out_path
from .office import office_to_pdf

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp"}
TEXT_EXT = {".txt", ".log", ".csv"}
HTML_EXT = {".html", ".htm"}
OFFICE_EXT = {".doc", ".docx", ".rtf", ".odt", ".xls", ".xlsx", ".ods", ".ppt", ".pptx", ".odp"}
NATIVE_EXT = {".xps", ".oxps", ".epub", ".svg", ".cbz", ".mobi", ".fb2"}
PAGE_SIZES = {"A4": (595.28, 841.89), "Carta": (612, 792)}


def supported_extensions() -> list:
    return sorted(IMAGE_EXT | TEXT_EXT | HTML_EXT | {".md"} | OFFICE_EXT | NATIVE_EXT)


def _upright_copy(path: str) -> str:
    """Las fotos del móvil traen una marca de orientación (EXIF) en vez de estar giradas de verdad. Si la tiene, se
    guarda una copia ya derecha en una carpeta temporal y se devuelve su ruta; si no, la misma ruta."""
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as im:
            if im.format not in ("JPEG", "MPO", "TIFF", "PNG", "WEBP"):
                return path
            if im.format == "WEBP":                                # PyMuPDF no lee WEBP: se pasa a PNG (con transparencia)
                fixed = ImageOps.exif_transpose(im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") else im.convert("RGB"))
                tmp = Path(tempfile.mkdtemp(prefix="pdfm_img_")) / (Path(path).stem + ".png")
                fixed.save(tmp, "PNG")
                return str(tmp)
            if (im.getexif().get(0x0112, 1) or 1) == 1:
                return path
            fixed = ImageOps.exif_transpose(im)
            tmp = Path(tempfile.mkdtemp(prefix="pdfm_img_")) / (Path(path).stem + (".jpg" if im.format in ("JPEG", "MPO") else ".png"))
            if tmp.suffix == ".jpg":
                fixed.convert("RGB").save(tmp, "JPEG", quality=95, subsampling=0)
            else:
                fixed.save(tmp, "PNG")
            return str(tmp)
    except Exception:
        return path


def images_to_pdf(paths: list, page_size: str = "A4", margin: float = 24.0, dest_name: str = "") -> str:
    """Una imagen por página. page_size 'Ajustar' = cada página del tamaño de su imagen; 'A4'/'Carta' = centrada."""
    if not paths:
        raise ToolError("No hay imágenes.")
    doc = fitz.open()
    for p in paths:
        orig = p
        p = _upright_copy(p)                                      # aplica la orientación de las fotos de móvil
        try:
            img = fitz.open(p)                                    # soporta también TIFF de varias páginas
            for k in range(len(img)):
                pix = img[k].get_pixmap(dpi=150) if len(img) > 1 else None
                src = fitz.Pixmap(p) if pix is None else pix
                w, h = src.width * 72 / 96, src.height * 72 / 96
                if page_size == "Ajustar":
                    page = doc.new_page(width=w, height=h)
                    rect = page.rect
                else:
                    pw, ph = PAGE_SIZES.get(page_size, PAGE_SIZES["A4"])
                    if w > h:
                        pw, ph = ph, pw
                    page = doc.new_page(width=pw, height=ph)
                    rect = fitz.Rect(margin, margin, pw - margin, ph - margin)
                if pix is None:
                    page.insert_image(rect, filename=p)
                else:
                    page.insert_image(rect, pixmap=pix)
            img.close()
        except Exception:
            doc.close()
            raise ToolError("No se pudo leer la imagen «{name}».", name=Path(orig).name)
        finally:
            if p != orig:                                         # la copia girada solo hacía falta aquí
                shutil.rmtree(Path(p).parent, ignore_errors=True)
    dest = _unique(common.DOWNLOADS / ((dest_name or (Path(paths[0]).stem if len(paths) == 1 else "imagenes")) + ".pdf"))
    doc.save(str(dest), garbage=3, deflate=True)
    doc.close()
    return str(dest)


_CSS = ("body{font-family:sans-serif;font-size:11pt;line-height:1.35;} h1{font-size:20pt;} h2{font-size:16pt;} "
        "h3{font-size:13pt;} pre,code{font-family:monospace;font-size:9.5pt;} "
        "pre{white-space:pre-wrap;overflow-wrap:break-word;} table{border-collapse:collapse;} "
        "td,th{border:1px solid #999;padding:3px 6px;} blockquote{margin-left:14pt;color:#555;}")


def _md_to_html(text: str) -> str:
    """Markdown básico: títulos, negrita, cursiva, código, listas, citas y enlaces."""
    out, in_list, in_code = [], None, False
    def inline(s):
        s = html.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", s)
        return re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
    def close_list():
        nonlocal in_list
        if in_list:
            out.append(f"</{in_list}>")
            in_list = None
    for line in text.splitlines():
        if line.strip().startswith("```"):
            close_list()
            out.append("</pre>" if in_code else "<pre>")
            in_code = not in_code
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m:
            close_list()
            out.append(f"<h{len(m.group(1))}>{inline(m.group(2))}</h{len(m.group(1))}>")
            continue
        m = re.match(r"^\s*([-*+]|\d+[.)])\s+(.*)", line)
        if m:
            tag = "ol" if m.group(1)[0].isdigit() else "ul"
            if in_list != tag:
                close_list()
                out.append(f"<{tag}>")
                in_list = tag
            out.append(f"<li>{inline(m.group(2))}</li>")
            continue
        close_list()
        if line.startswith(">"):
            out.append(f"<blockquote>{inline(line.lstrip('> '))}</blockquote>")
        elif line.strip() in ("---", "***"):
            out.append("<hr/>")
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
    close_list()
    return "\n".join(out)


def _read_text(path: str) -> str:
    raw = Path(path).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


MAX_TEXT_PAGES = 10000


def _html_to_pdf(html_text: str, dest: Path, base_dir: str, page_size: str = "A4"):
    pw, ph = PAGE_SIZES.get(page_size, PAGE_SIZES["A4"])
    mediabox = fitz.Rect(0, 0, pw, ph)
    where = mediabox + (48, 48, -48, -48)
    story = fitz.Story(html=html_text, user_css=_CSS, archive=fitz.Archive(base_dir) if base_dir else None)
    writer = fitz.DocumentWriter(str(dest))
    more = 1
    guard = 0
    while more:
        if guard >= MAX_TEXT_PAGES:            # nunca se entrega un PDF cortado como si estuviera completo
            writer.close()
            raise ToolError("El archivo es demasiado largo: pasaría de {n} páginas.", n=MAX_TEXT_PAGES)
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
        guard += 1
    writer.close()


def text_to_pdf(path: str, page_size: str = "A4") -> str:
    ext = Path(path).suffix.lower()
    text = _read_text(path)
    if ext == ".md":
        body = _md_to_html(text)
    elif ext in HTML_EXT:
        body = text
    else:
        body = "<pre>" + html.escape(text) + "</pre>"
    dest = out_path(path, "")
    if dest.suffix.lower() != ".pdf":
        dest = dest.with_suffix(".pdf")
    try:
        _html_to_pdf(body, dest, str(Path(path).parent) if ext in HTML_EXT else "", page_size)
    except ToolError:
        dest.unlink(missing_ok=True)
        raise
    except Exception:
        dest.unlink(missing_ok=True)
        raise ToolError("No se pudo convertir ese archivo de texto.")
    return str(dest)


def native_to_pdf(path: str) -> str:
    """XPS, EPUB, SVG, CBZ… que PyMuPDF abre directamente."""
    try:
        doc = fitz.open(path)
        data = doc.convert_to_pdf()
        doc.close()
        pdf = fitz.open("pdf", data)
        dest = out_path(path, "")
        dest = dest.with_suffix(".pdf")
        pdf.save(str(dest), garbage=3, deflate=True)
        pdf.close()
        return str(dest)
    except Exception:
        raise ToolError("No se pudo convertir ese archivo.")


def convert_to_pdf(paths: list, page_size: str = "A4") -> list:
    """Convierte varios archivos. Devuelve [(origen, ruta_pdf_o_None, mensaje_de_error)]. Las imágenes se juntan
    en un solo PDF si son varias y todas imágenes ('Ajustar' / A4 / Carta)."""
    results = []
    imgs = [p for p in paths if Path(p).suffix.lower() in IMAGE_EXT]
    others = [p for p in paths if p not in imgs]
    if imgs:
        try:
            out = images_to_pdf(imgs, page_size)
            results.append((", ".join(Path(p).name for p in imgs)[:80], out, ""))
        except ToolError as e:
            results.append((imgs[0], None, str(e)))
    for p in others:
        ext = Path(p).suffix.lower()
        try:
            if ext in TEXT_EXT or ext in HTML_EXT or ext == ".md":
                out = text_to_pdf(p, page_size)
            elif ext in OFFICE_EXT:
                out = office_to_pdf(p)
            elif ext in NATIVE_EXT:
                out = native_to_pdf(p)
            else:
                raise ToolError("No sé convertir archivos «{ext}».", ext=ext)
            results.append((p, out, ""))
        except ToolError as e:
            results.append((p, None, str(e)))
    return results


def accepted_extensions() -> set:
    """Todo lo que el programa sabe abrir al cargarlo: PDF y lo que se convierte a PDF."""
    return {".pdf"} | set(supported_extensions())


def convert_one(path: str, page_size: str = "Ajustar") -> str:
    """Convierte UN archivo (foto, texto, HTML, Office…) a PDF y devuelve su ruta. Las fotos conservan su tamaño."""
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXT:
        return images_to_pdf([path], page_size)
    if ext in TEXT_EXT or ext in HTML_EXT or ext == ".md":
        return text_to_pdf(path)
    if ext in OFFICE_EXT:
        return office_to_pdf(path)
    if ext in NATIVE_EXT:
        return native_to_pdf(path)
    raise ToolError("No sé abrir archivos «{ext}».", ext=ext)
