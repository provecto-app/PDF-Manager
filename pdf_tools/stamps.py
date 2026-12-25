# -*- coding: utf-8 -*-
"""Marca de agua y numeración de páginas."""
import math
import os
import re

import fitz

from .common import ToolError, _open, out_path

WM_COLORS = {"Gris": (0.5, 0.5, 0.5), "Rojo": (0.8, 0.1, 0.1), "Azul": (0.1, 0.3, 0.8), "Negro": (0, 0, 0),
             "Verde": (0.1, 0.55, 0.25), "Naranja": (0.9, 0.5, 0.1), "Amarillo": (0.85, 0.75, 0.1),
             "Rosa": (0.9, 0.4, 0.65), "Morado": (0.5, 0.25, 0.75)}


def _resolve_wm_color(color):
    """Acepta un nombre de WM_COLORS, un «#rrggbb» o una tupla (r, g, b) en 0..1."""
    if color is None:
        return WM_COLORS["Gris"]
    if isinstance(color, str):
        if color.startswith("#") and len(color) == 7:
            return tuple(int(color[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
        return WM_COLORS.get(color, WM_COLORS["Gris"])
    return tuple(float(v) for v in color)


def parse_pages(spec: str, n: int) -> list:
    """'1-3, 5, 8-' → [0,1,2,4,7,…] (base 0). Vacío = todas. 'impares' / 'pares' también valen."""
    spec = (spec or "").strip().lower()
    if not spec or spec in ("todas", "all"):
        return list(range(n))
    if spec.startswith("impar"):
        return list(range(0, n, 2))
    if spec.startswith("par"):
        return list(range(1, n, 2))
    out = set()
    for part in spec.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", part)
        if m:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else n
            out.update(range(max(a, 1) - 1, min(b, n)))
        elif part.isdigit():
            if 1 <= int(part) <= n:
                out.add(int(part) - 1)
        else:
            raise ToolError("No entiendo «{part}» en las páginas. Usa por ejemplo: 1-3, 5, 8-", part=part)
    return sorted(out)


def _wm_font():
    """Arial de Windows (tiene tildes y ñ); si no, la fuente estándar del PDF."""
    for p in (r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf"):
        if os.path.exists(p):
            return p
    return None


def _page_font(page, fontfile: str | None, name: str) -> tuple:
    """(nombre de fuente para insert_text, fitz.Font). Sin `fontfile` (Linux, macOS) incrusta la Helvetica que trae
    PyMuPDF: usar «helv» a secas chocaría con la de ese nombre que ya pueda tener la página y saldría mal codificada."""
    if fontfile:
        font = fitz.Font(fontfile=fontfile)
        page.insert_font(fontname=name, fontfile=fontfile)
    else:
        font = fitz.Font("helv")
        page.insert_font(fontname=name, fontbuffer=font.buffer)
    return name, font


def _covered_by_image(page) -> bool:
    """¿Tapa la página entera algo opaco (un escaneo, un fondo de color)? Entonces lo que se ponga detrás no se ve."""
    r = fitz.Rect(page.rect * page.derotation_matrix).normalize()
    need = 0.8 * r.get_area()
    # get_bboxlog da las cajas con el giro de la página ya aplicado o sin él según el caso: basta comparar el área
    return any(kind in ("fill-image", "fill-path", "fill-shade") and fitz.Rect(box).get_area() >= need
               for kind, box in (e[:2] for e in page.get_bboxlog()))


def _apply_watermark(doc, text: str = "", image: str = "", opacity: float = 0.25, angle: float = 45.0,
                      size: float = 0.0, color="Gris", pages: str = "", tile: bool = False):
    """Pinta la marca de agua en `doc` (ya abierto), sin guardar nada. size=0: automático (ocupa ~70 % del ancho)."""
    text = (text or "").strip()
    if not text and not image:
        raise ToolError("Escribe el texto de la marca de agua o elige una imagen.")
    idx = parse_pages(pages, len(doc))
    if not idx:
        raise ToolError("Esas páginas no existen en este documento.")
    col = _resolve_wm_color(color)
    fontfile = _wm_font()
    for i in idx:
        page = doc[i]
        r = page.rect                                        # como se ve, con el giro de la página
        rot, back = page.rotation, page.derotation_matrix    # se dibuja en la hoja sin girar: hay que deshacer el giro
        over = _covered_by_image(page)
        if image:
            iw, ih = fitz.Pixmap(image).width, fitz.Pixmap(image).height
            w = r.width * 0.6
            h = w * ih / max(iw, 1)
            centers = [fitz.Point(r.width / 2, r.height / 2)]
            if tile:
                centers = [fitz.Point(x, y) for y in (r.height * 0.2, r.height * 0.5, r.height * 0.8)
                           for x in (r.width * 0.25, r.width * 0.75)]
                w, h = r.width * 0.3, r.width * 0.3 * ih / max(iw, 1)
            for c in centers:
                c = c * back
                box = fitz.Rect(c.x - w / 2, c.y - h / 2, c.x + w / 2, c.y + h / 2)
                _stamp_image_alpha(doc, page, box, image, opacity, angle - rot, rot, over)
            continue
        fname, font = _page_font(page, fontfile, "pdfmwm")
        ca, sa = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
        span_w = 0.34 if tile else 0.86                      # fracción de la página que puede ocupar
        lmax = min(r.width * span_w / max(ca, 0.12), r.height * (0.3 if tile else 0.86) / max(sa, 0.12))
        fs = size or max(10.0, min(140.0, 100.0 * lmax / max(font.text_length(text, fontsize=100), 1)))
        tw_w = font.text_length(text, fontsize=fs)
        centers = [fitz.Point(r.width / 2, r.height / 2)]
        if tile:
            centers = [fitz.Point(x, y) for y in (r.height * 0.18, r.height * 0.5, r.height * 0.82)
                       for x in (r.width * 0.27, r.width * 0.73)]
        for c in centers:
            c = c * back
            origin = fitz.Point(c.x - tw_w / 2, c.y + fs * 0.3)
            morph = (c, fitz.Matrix(rot - angle)) if (rot - angle) % 360 else None
            page.insert_text(origin, text, fontsize=fs, fontname=fname, color=col,
                             fill_opacity=opacity, stroke_opacity=opacity, overlay=over, morph=morph)


def watermark(path: str, text: str = "", image: str = "", opacity: float = 0.25, angle: float = 45.0,
              size: float = 0.0, color="Gris", pages: str = "", tile: bool = False, password: str = "") -> str:
    """Marca de agua de texto o imagen en las páginas elegidas, guardada como PDF nuevo. size=0: automático.
    Se pinta con transparencia y queda detrás del contenido, para no tapar nada; en las páginas que son una imagen
    entera (escaneos) va por delante, porque detrás no se vería."""
    doc = _open(path, password)
    try:
        _apply_watermark(doc, text=text, image=image, opacity=opacity, angle=angle, size=size, color=color,
                          pages=pages, tile=tile)
        dest = out_path(path, "_marca")
        doc.save(str(dest), garbage=3, deflate=True)
    finally:
        doc.close()
    return str(dest)


def _stamp_image_alpha(doc, page, box, image_path, opacity, angle, rot: int = 0, over: bool = False):
    """Imagen con opacidad y giro cualquiera (se prepara con Pillow y se inserta como PNG con transparencia)."""
    import io
    from PIL import Image
    try:
        im = Image.open(image_path).convert("RGBA")
    except Exception:
        raise ToolError("No se pudo leer la imagen de la marca de agua.")
    alpha = im.getchannel("A").point(lambda v: int(v * max(0.0, min(1.0, opacity))))
    im.putalpha(alpha)
    im.thumbnail((1600, 1600))
    if angle:
        im = im.rotate(angle, expand=True, resample=Image.BICUBIC)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    cx, cy = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
    ratio = im.height / im.width
    w = box.width
    if rot % 180 == 90:                                        # página girada un cuarto de vuelta: ancho y alto se cambian
        w = box.width / max(ratio, 0.01)
    rect = fitz.Rect(cx - w / 2, cy - w * ratio / 2, cx + w / 2, cy + w * ratio / 2)
    page.insert_image(rect, stream=buf.getvalue(), overlay=over, keep_proportion=True)


# ── Numerar páginas ────────────────────────────────────────────────────────
PN_POSITIONS = ("Abajo centro", "Abajo izquierda", "Abajo derecha",
                "Arriba centro", "Arriba izquierda", "Arriba derecha")
PN_FORMATS = ("{n}", "Página {n}", "Página {n} de {total}", "{n} / {total}", "- {n} -")


def _apply_page_numbers(doc, start: int = 1, fmt: str = "{n}", position: str = "Abajo centro",
                         size: float = 11.0, color="Negro", margin: float = 26.0, pages: str = ""):
    """Escribe el número en las páginas elegidas de `doc` (ya abierto), sin guardar nada. El primer número de
    `pages` recibe `start`; el resto sigue contando de uno en uno, aunque haya páginas sin numerar entre medias."""
    idx = parse_pages(pages, len(doc))
    if not idx:
        raise ToolError("Esas páginas no existen en este documento.")
    col = _resolve_wm_color(color)
    fontfile = _wm_font()
    total = start + len(idx) - 1
    top = position.startswith("Arriba")
    left = position.endswith("izquierda")
    right = position.endswith("derecha")
    for n, i in enumerate(idx, start=start):
        page = doc[i]
        r = page.rect
        fname, font = _page_font(page, fontfile, "pdfmpn")
        label = fmt.replace("{total}", str(total)).replace("{n}", str(n))
        tw = font.text_length(label, fontsize=size)
        y = margin + size * 0.8 if top else r.height - margin
        x = margin if left else (r.width - margin - tw if right else (r.width - tw) / 2)
        # x, y están en la página tal como se ve; en las giradas hay que pasarlos a la hoja sin girar
        page.insert_text(fitz.Point(x, y) * page.derotation_matrix, label, fontsize=size, fontname=fname,
                         color=col, overlay=True, rotate=page.rotation)


def number_pages(path: str, start: int = 1, fmt: str = "{n}", position: str = "Abajo centro", size: float = 11.0,
                  color="Negro", margin: float = 26.0, pages: str = "", password: str = "") -> dict:
    """Añade el número de página a las páginas elegidas, guardado como PDF nuevo."""
    doc = _open(path, password)
    try:
        idx_len = len(parse_pages(pages, len(doc)))
        _apply_page_numbers(doc, start=start, fmt=fmt, position=position, size=size, color=color,
                            margin=margin, pages=pages)
        dest = out_path(path, "_numerado")
        doc.save(str(dest), garbage=3, deflate=True)
    finally:
        doc.close()
    return {"out": str(dest), "n": idx_len}
