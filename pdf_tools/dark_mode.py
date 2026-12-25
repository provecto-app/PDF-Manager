# -*- coding: utf-8 -*-
"""Invertir colores (modo oscuro)."""
import re

import fitz

from .common import ToolError, _open, out_path
from .stamps import parse_pages

INVERT_BACKGROUNDS = {"Negro": (0.0, 0.0, 0.0), "Gris oscuro": (0.12, 0.12, 0.12)}

_NUM = rb'-?\d*\.?\d+'
_CMYK_COLOR_RE = re.compile(rb'(' + _NUM + rb')\s+(' + _NUM + rb')\s+(' + _NUM + rb')\s+(' + _NUM + rb')\s+(k|K)\b')
_RGB_COLOR_RE = re.compile(rb'(' + _NUM + rb')\s+(' + _NUM + rb')\s+(' + _NUM + rb')\s+(rg|RG)\b')
_GRAY_COLOR_RE = re.compile(rb'(' + _NUM + rb')\s+(g|G)\b')
_SCN4_RE = re.compile(rb'(' + _NUM + rb')\s+(' + _NUM + rb')\s+(' + _NUM + rb')\s+(' + _NUM + rb')\s+(scn|SCN)\b')
_SCN3_RE = re.compile(rb'(' + _NUM + rb')\s+(' + _NUM + rb')\s+(' + _NUM + rb')\s+(scn|SCN)\b')
_SCN1_RE = re.compile(rb'(' + _NUM + rb')\s+(scn|SCN)\b')


def _fmt_num(v: float) -> bytes:
    v = max(0.0, min(1.0, v))
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return (s or "0").encode()


def _invert_n(n: int):
    def sub(m):
        return b" ".join(_fmt_num(1 - float(m.group(i))) for i in range(1, n + 1)) + b" " + m.group(n + 1)
    return sub


def _invert_content_colors(data: bytes) -> bytes:
    """Invierte (255 − valor, en cada canal) los colores de relleno/trazo de texto y gráficos vectoriales de un
    flujo de contenido ya limpiado (`page.clean_contents()`). No toca las imágenes (son objetos aparte, pintados
    con `Do`, no un color de relleno) ni los patrones/sombreados con nombre (p. ej. `/P1 scn`): esos se dejan tal
    cual, por ser muy poco frecuentes y arriesgado tocarlos a ciegas."""
    data = _CMYK_COLOR_RE.sub(_invert_n(4), data)
    data = _RGB_COLOR_RE.sub(_invert_n(3), data)
    data = _GRAY_COLOR_RE.sub(_invert_n(1), data)
    data = _SCN4_RE.sub(_invert_n(4), data)
    data = _SCN3_RE.sub(_invert_n(3), data)
    data = _SCN1_RE.sub(_invert_n(1), data)
    return data


def _page_luminosity(page) -> float:
    """Brillo medio aproximado de la página, de 0 (negro) a 1 (blanco)."""
    pix = page.get_pixmap(matrix=fitz.Matrix(0.15, 0.15), colorspace=fitz.csGRAY, alpha=False)
    data = pix.samples
    return sum(data) / (len(data) * 255) if data else 1.0


def _invert_image_xref(page, xref: int):
    """Invierte los colores de una imagen (255 − valor en cada canal), dejando su transparencia tal cual."""
    from PIL import Image, ImageOps
    import io
    pix = fitz.Pixmap(page.parent, xref)
    if pix.colorspace is None or pix.colorspace.n not in (1, 3):
        pix = fitz.Pixmap(fitz.csRGB, pix)
    if pix.alpha:
        rgb = fitz.Pixmap(pix, 0)
        img = Image.frombytes("RGB", (rgb.width, rgb.height), rgb.samples)
        alpha_img = Image.frombytes("L", (pix.width, pix.height), pix.samples[pix.n - 1::pix.n])
    else:
        img = Image.frombytes("RGB" if pix.n == 3 else "L", (pix.width, pix.height), pix.samples)
        alpha_img = None
    inv = ImageOps.invert(img.convert("RGB"))
    if alpha_img is not None:
        inv.putalpha(alpha_img)
    buf = io.BytesIO()
    inv.save(buf, "PNG")
    page.replace_image(xref, pixmap=fitz.Pixmap(buf.getvalue()))


def _apply_invert(doc, mode: str = "smart", background: str = "Negro", keep_dark_pages: bool = True,
                  pages: str = "") -> int:
    """Pasa a modo oscuro las páginas elegidas de `doc` (ya abierto), sin guardar nada. Devuelve cuántas tocó."""
    if mode not in ("smart", "full"):
        raise ToolError("Modo no válido.")
    idx = parse_pages(pages, len(doc))
    if not idx:
        raise ToolError("Esas páginas no existen en este documento.")
    bg = INVERT_BACKGROUNDS.get(background, INVERT_BACKGROUNDS["Negro"])
    dark = {i: _page_luminosity(doc[i]) < 0.35 for i in idx} if keep_dark_pages else {}
    all_dark = bool(dark) and all(dark.values())
    done_images = set()
    n = 0
    for i in idx:
        if keep_dark_pages and dark.get(i) and not all_dark:
            continue
        page = doc[i]
        page.clean_contents()
        contents = page.get_contents()
        if contents:
            # Lo que no indica color se pinta en negro (el valor por defecto de un PDF): se pone en blanco al empezar,
            # o ese texto quedaría negro sobre negro
            doc.update_stream(contents[0], b"1 g 1 G\n" + _invert_content_colors(page.read_contents()))
        page.draw_rect(page.rect * page.derotation_matrix, color=None, fill=bg, overlay=False)
        if mode == "full":
            for im in page.get_images(full=True):
                if im[0] in done_images:
                    continue
                done_images.add(im[0])
                try:
                    _invert_image_xref(page, im[0])
                except Exception:
                    pass
        n += 1
    return n


def invert_colors(path: str, mode: str = "smart", background: str = "Negro", keep_dark_pages: bool = True,
                  pages: str = "", password: str = "") -> dict:
    """Pasa el PDF a modo oscuro, guardado como PDF nuevo. mode='smart' («Oscuro, conservar colores»): invierte
    el texto y los gráficos vectoriales, deja las fotos tal cual. mode='full' («Invertir todos los colores»):
    además invierte las fotos, como un negativo. En los dos casos el texto sigue siendo texto de verdad: se puede
    buscar y copiar igual que antes. Con keep_dark_pages, las páginas que ya son mayormente oscuras no se tocan
    (salvo que lo sean todas)."""
    doc = _open(path, password)
    try:
        n = _apply_invert(doc, mode=mode, background=background, keep_dark_pages=keep_dark_pages, pages=pages)
        dest = out_path(path, "_oscuro")
        doc.save(str(dest), garbage=3, deflate=True)
        return {"out": str(dest), "n": n, "n_total": len(parse_pages(pages, len(doc)))}
    finally:
        doc.close()
