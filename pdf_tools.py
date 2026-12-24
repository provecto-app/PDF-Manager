# -*- coding: utf-8 -*-
"""
pdf_tools.py — Herramientas de archivo completo: comprimir, bloquear y desbloquear con contraseña, marca de agua,
aplanar, reparar, convertir a PDF (imágenes, texto, Markdown, HTML, Word/Excel/PowerPoint si hay Office o
LibreOffice) y OCR. Sin dependencias de interfaz. Cada función recibe rutas y devuelve un resultado simple;
los errores esperables (contraseña incorrecta, falta un motor…) llegan como ToolError con un mensaje claro.
"""
import html
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import fitz
import numfix
import userdirs
from i18n import tr

DOWNLOADS = userdirs.downloads_dir()


class ToolError(Exception):
    """Fallo esperable, con un mensaje listo para enseñar al usuario (se traduce aquí: se escribe en español, con los
    datos variables como {nombre})."""

    def __init__(self, msg: str, **values):
        super().__init__(tr(msg, **values))


_unique = userdirs.unique_path


def out_path(src: str, suffix: str, ext: str = ".pdf") -> Path:
    DOWNLOADS.mkdir(exist_ok=True)
    return _unique(DOWNLOADS / f"{Path(src).stem}{suffix}{ext}")


def _open(path: str, password: str = ""):
    doc = fitz.open(path)
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            doc.close()
            raise ToolError("Este PDF tiene contraseña de apertura. Desbloquéalo primero (o escribe la contraseña).")
    return doc


def is_locked(path: str) -> bool:
    """True si hace falta contraseña para abrir el PDF."""
    try:
        d = fitz.open(path)
        r = d.needs_pass
        d.close()
        return bool(r)
    except Exception:
        return False


# ── Comprimir ─────────────────────────────────────────────────────────────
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


# ── Bloquear / desbloquear ────────────────────────────────────────────────
def lock(path: str, user_pw: str, owner_pw: str = "", allow_print: bool = True, allow_copy: bool = False,
         allow_edit: bool = False, allow_annot: bool = False, password: str = "") -> str:
    """Cifra con AES-256. user_pw: para abrirlo (puede ir vacío si solo se quieren restricciones).
    owner_pw: para quitar las restricciones. Tiene que ser distinta de la de apertura: con la misma, quien abre el
    PDF entra como propietario y las restricciones no se le aplican. Si va vacía se pone una al azar."""
    if not user_pw and not (not allow_print or not allow_copy or not allow_edit or not allow_annot):
        raise ToolError("Escribe una contraseña de apertura o quita algún permiso.")
    if user_pw and owner_pw == user_pw:
        raise ToolError("La contraseña de propietario tiene que ser distinta de la de apertura: si no, los permisos no "
                        "se aplican.")
    perm = int(fitz.PDF_PERM_ACCESSIBILITY)
    if allow_print:
        perm |= int(fitz.PDF_PERM_PRINT) | int(fitz.PDF_PERM_PRINT_HQ)
    if allow_copy:
        perm |= int(fitz.PDF_PERM_COPY)
    if allow_edit:
        perm |= int(fitz.PDF_PERM_MODIFY) | int(fitz.PDF_PERM_ASSEMBLE) | int(fitz.PDF_PERM_FORM)
    if allow_annot:
        perm |= int(fitz.PDF_PERM_ANNOTATE) | int(fitz.PDF_PERM_FORM)
    doc = _open(path, password)
    try:
        dest = out_path(path, "_protegido")
        doc.save(str(dest), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=user_pw,
                 owner_pw=owner_pw or os.urandom(16).hex(), permissions=perm, garbage=3, deflate=True)
    finally:
        doc.close()
    return str(dest)


def _has_encrypt_dict(doc) -> bool:
    """El archivo declara cifrado aunque se abra sin contraseña (solo restricciones de uso)."""
    try:
        return doc.xref_get_key(-1, "Encrypt")[0] != "null"
    except Exception:
        return False


def unlock(path: str, password: str = "") -> dict:
    """Quita la protección. Si hace falta contraseña de apertura y no es correcta, ToolError. Las restricciones
    sin contraseña de apertura (no copiar, no imprimir…) se quitan sin más."""
    doc = fitz.open(path)
    try:
        was_encrypted = doc.is_encrypted or _has_encrypt_dict(doc)
        needed = doc.needs_pass
        if needed and (not password or not doc.authenticate(password)):
            raise ToolError("Contraseña incorrecta." if password else "Este PDF necesita su contraseña para abrirse.")
        if not was_encrypted:
            raise ToolError("Este PDF no tiene ninguna protección.")
        dest = out_path(path, "_desbloqueado")
        doc.save(str(dest), encryption=fitz.PDF_ENCRYPT_NONE, garbage=3, deflate=True)
    finally:
        doc.close()
    return {"out": str(dest), "needed_password": needed}


# ── Marca de agua ─────────────────────────────────────────────────────────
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


# ── Invertir colores (modo oscuro) ──────────────────────────────────────────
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


# ── Comparar PDFs ────────────────────────────────────────────────────────
def _diff_image(pix_a, pix_b, dest: Path):
    """Imagen con las diferencias resaltadas en rojo sobre una mezcla en gris de ambas páginas. Devuelve además
    la fracción de píxeles que cambian (0 = idénticas)."""
    from PIL import Image, ImageChops
    ia = Image.frombytes("RGB", (pix_a.width, pix_a.height), pix_a.samples)
    ib = Image.frombytes("RGB", (pix_b.width, pix_b.height), pix_b.samples)
    if ib.size != ia.size:
        ib = ib.resize(ia.size)
    ga, gb = ia.convert("L"), ib.convert("L")
    diff = ImageChops.difference(ga, gb)
    changed = sum(diff.histogram()[28:])
    ratio = changed / max(ia.width * ia.height, 1)
    base = Image.blend(ga, gb, 0.5).convert("RGB")
    mask = diff.point(lambda v: 255 if v > 28 else 0)
    red = Image.new("RGB", ia.size, (224, 70, 70))
    Image.composite(red, base, mask).save(dest)
    return ratio


def compare_pdfs(path_a: str, path_b: str, password_a: str = "", password_b: str = "", dpi: int = 110) -> dict:
    """Compara dos PDFs página a página (texto y aspecto visual). Por cada página: 'igual', 'diferente',
    'añadida' (solo está en B) o 'quitada' (solo está en A); si es diferente, se guarda una imagen con lo que
    cambia resaltado en rojo. No modifica ninguno de los dos archivos."""
    doc_a = _open(path_a, password_a)
    try:
        doc_b = _open(path_b, password_b)
        try:
            na, nb = len(doc_a), len(doc_b)
            work_dir = Path(tempfile.mkdtemp(prefix="pdfm_cmp_"))
            zoom = dpi / 72.0
            pages = []
            counts = {"igual": 0, "diferente": 0, "añadida": 0, "quitada": 0}
            for i in range(max(na, nb)):
                has_a, has_b = i < na, i < nb
                if not has_a or not has_b:
                    status = "añadida" if has_b else "quitada"
                    counts[status] += 1
                    pages.append({"index": i, "status": status, "similarity": 0.0, "diff_image": "",
                                  "text_a": doc_a[i].get_text() if has_a else "",
                                  "text_b": doc_b[i].get_text() if has_b else ""})
                    continue
                pa, pb = doc_a[i], doc_b[i]
                ta, tb = pa.get_text(), pb.get_text()
                pixa = pa.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
                pixb = pb.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
                diff_path = work_dir / f"p{i}.png"
                ratio = _diff_image(pixa, pixb, diff_path)
                same = ratio < 0.003 and ta.strip() == tb.strip()
                status = "igual" if same else "diferente"
                counts[status] += 1
                pages.append({"index": i, "status": status, "similarity": round(1 - ratio, 4),
                              "diff_image": "" if same else str(diff_path), "text_a": ta, "text_b": tb})
            return {"pages": pages, "n_a": na, "n_b": nb, "work_dir": str(work_dir),
                    "identical": counts["diferente"] == counts["añadida"] == counts["quitada"] == 0, **counts}
        finally:
            doc_b.close()
    finally:
        doc_a.close()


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


# ── Analizar (información del PDF) ──────────────────────────────────────────
PERM_LABELS = (
    (fitz.PDF_PERM_PRINT, "Imprimir"), (fitz.PDF_PERM_PRINT_HQ, "Imprimir en alta calidad"),
    (fitz.PDF_PERM_COPY, "Copiar texto/imágenes"), (fitz.PDF_PERM_MODIFY, "Modificar el contenido"),
    (fitz.PDF_PERM_ANNOTATE, "Anotar"), (fitz.PDF_PERM_FORM, "Rellenar formularios"),
    (fitz.PDF_PERM_ASSEMBLE, "Insertar/quitar/ordenar páginas"), (fitz.PDF_PERM_ACCESSIBILITY, "Accesibilidad"),
)


def _decode_permissions(perm: int) -> list:
    return [label for flag, label in PERM_LABELS if perm & int(flag)]


def inspect_pdf(path: str, password: str = "") -> dict:
    """Examina el PDF y devuelve sus propiedades, sin modificarlo: versión, páginas (tamaño y orientación),
    metadatos, cifrado y permisos, fuentes, imágenes, formulario y marcadores."""
    needed = is_locked(path)
    doc = fitz.open(path)
    try:
        if needed:
            if not password or not doc.authenticate(password):
                raise ToolError("Contraseña incorrecta." if password else
                                "Este PDF necesita su contraseña para abrirse.")
        meta = doc.metadata or {}
        n = len(doc)
        sizes = {}
        for i in range(n):
            r = doc[i].rect
            key = (round(r.width), round(r.height))
            sizes[key] = sizes.get(key, 0) + 1
        page_sizes = [{"width": w, "height": h, "n": c,
                      "orientation": "horizontal" if w > h else "vertical"} for (w, h), c in sizes.items()]
        fonts, images = {}, {}
        for i in range(n):
            for f in doc[i].get_fonts():
                key = (f[3], f[2])
                if key not in fonts:
                    fonts[key] = {"name": f[3], "type": f[2], "embedded": f[1] != "n/a"}
            for im in doc[i].get_images():
                key = im[0]
                if key not in images:
                    images[key] = {"width": im[2], "height": im[3], "colorspace": im[5] or "?"}
        toc = doc.get_toc(simple=True)
        n_widgets = sum(len(list(doc[i].widgets() or [])) for i in range(n)) if doc.is_form_pdf else 0
        was_encrypted = doc.is_encrypted or _has_encrypt_dict(doc)
        return {
            "path": path, "size": os.path.getsize(path), "version": meta.get("format") or "?", "pages": n,
            "page_sizes": page_sizes, "metadata": {k: v for k, v in meta.items() if k not in ("format", "encryption")},
            "needs_password": bool(needed), "encrypted": was_encrypted,
            "permissions": _decode_permissions(doc.permissions) if was_encrypted else [],
            "fonts": sorted(fonts.values(), key=lambda f: f["name"]),
            "n_images": len(images), "images": sorted(images.values(), key=lambda im: -im["width"] * im["height"])[:30],
            "is_form": bool(doc.is_form_pdf), "n_form_fields": n_widgets,
            "n_bookmarks": len(toc), "bookmarks": [t[1] for t in toc[:30]],
            "signed": _looks_signed(doc),
        }
    finally:
        doc.close()


def _looks_signed(doc) -> bool:
    """Hay al menos un campo de firma digital (no dice si es válida: para eso, «Verificar firmas»)."""
    try:
        for i in range(len(doc)):
            for w in (doc[i].widgets() or []):
                if getattr(w, "field_type_string", "") == "Signature":
                    return True
    except Exception:
        pass
    return False


def verify_signatures(path: str, password: str = "") -> dict:
    """Comprueba las firmas digitales de un PDF: quién firmó (según su certificado), cuándo, si la firma es
    íntegra y si el documento se modificó después de firmarlo. No comprueba la cadena de confianza del
    certificado (necesitaría la lista de confianza de la UE, que no está incluida): no dice si el firmante es
    de verdad quien dice ser, ni si la firma es «cualificada» en el sentido legal, solo si el documento está
    tal cual estaba cuando se firmó."""
    import logging
    for name in ("pyhanko_certvalidator", "pyhanko"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    try:
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature
    except ImportError:
        raise ToolError("Falta la librería «pyhanko» para comprobar firmas.")
    try:
        with open(path, "rb") as fh:
            reader = PdfFileReader(fh, strict=False)
            if reader.encrypt_dict is not None:
                res = reader.decrypt(password or "")
                if not res or getattr(res, "value", None) == 0:
                    raise ToolError("Contraseña incorrecta." if password else
                                    "Este PDF necesita su contraseña para abrirse.")
            sigs = list(reader.embedded_signatures)
            out = []
            for sig in sigs:
                try:
                    status = validate_pdf_signature(sig)
                except Exception as e:
                    out.append({"field": sig.field_name, "error": f"No se pudo comprobar: {e}"})
                    continue
                cert = status.signing_cert
                out.append({
                    "field": sig.field_name,
                    "signer": cert.subject.human_friendly if cert else "(desconocido)",
                    "issuer": cert.issuer.human_friendly if cert else "(desconocido)",
                    "signing_time": str(status.signer_reported_dt) if status.signer_reported_dt else None,
                    "intact": bool(status.intact),
                    "crypto_valid": bool(status.valid),
                    "modified_after": status.modification_level.name if status.modification_level else "UNKNOWN",
                    "entire_file": status.coverage.name == "ENTIRE_FILE" if status.coverage else False,
                })
            return {"path": path, "n": len(sigs), "signatures": out}
    except ToolError:
        raise
    except Exception as e:
        raise ToolError("No se han podido leer las firmas de este PDF: {e}", e=e)


# ── Convertir a PDF ───────────────────────────────────────────────────────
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
    dest = _unique(DOWNLOADS / ((dest_name or (Path(paths[0]).stem if len(paths) == 1 else "imagenes")) + ".pdf"))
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


# La conversión con el propio Word/Excel/PowerPoint (automatización COM) está DESACTIVADA hasta verificarla: en las
# primeras pruebas fallaba y dejaba procesos de Office abiertos. LibreOffice (línea de comandos) sí está activa.
OFFICE_COM_ENABLED = False


def office_engines() -> dict:
    """Qué programas hay en este equipo para convertir Word/Excel/PowerPoint."""
    found = {"word": False, "excel": False, "powerpoint": False, "libreoffice": None}
    if os.name == "nt":
        for key, prog in (("word", "Word.Application"), ("excel", "Excel.Application"),
                          ("powerpoint", "PowerPoint.Application")):
            try:
                r = subprocess.run(["reg", "query", rf"HKCR\{prog}\CLSID"], capture_output=True, timeout=5,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                found[key] = r.returncode == 0
            except Exception:
                pass
    for cand in (shutil.which("soffice"), shutil.which("libreoffice"),
                 r"C:\Program Files\LibreOffice\program\soffice.exe",
                 r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
                 "/Applications/LibreOffice.app/Contents/MacOS/soffice",
                 str(Path.home() / "Applications" / "LibreOffice.app" / "Contents" / "MacOS" / "soffice")):
        if cand and os.path.exists(cand):
            found["libreoffice"] = cand
            break
    return found


_LO_STABLE_INDEX = "https://download.documentfoundation.org/libreoffice/stable/"


def libreoffice_installer_info() -> dict:
    """Resuelve la última versión estable de LibreOffice para Windows de 64 bits y el tamaño del instalador oficial
    (sin descargar nada). {"version", "url", "filename", "size"}. ToolError si no se puede comprobar (sin internet,
    la página ha cambiado de formato…)."""
    import net
    try:
        index = net.get_text(_LO_STABLE_INDEX, "libreoffice_index", timeout=15)
    except net.NetError as e:
        raise ToolError("No se ha podido comprobar la última versión de LibreOffice: {e}", e=e) from e
    versions = re.findall(r'href="(\d+\.\d+\.\d+)/"', index)
    if not versions:
        raise ToolError("No se ha podido determinar la última versión de LibreOffice.")
    version = max(versions, key=lambda v: tuple(int(x) for x in v.split(".")))
    filename = f"LibreOffice_{version}_Win_x86-64.msi"
    url = f"{_LO_STABLE_INDEX}{version}/win/x86_64/{filename}"
    size = net.content_length(url, "libreoffice_download")
    return {"version": version, "url": url, "filename": filename, "size": size}


def download_libreoffice_installer(info: dict, progress=None) -> str:
    """Descarga el instalador oficial de LibreOffice (el .msi que da `libreoffice_installer_info`) a una carpeta
    temporal. `progress(bytes_recibidos, bytes_totales)` si se da. Devuelve la ruta local del .msi descargado."""
    import net
    dest_dir = Path(tempfile.mkdtemp(prefix="pdfm_lodl_"))
    dest = dest_dir / info["filename"]
    try:
        net.download_to(info["url"], "libreoffice_download", dest, max_bytes=1024 * 1024 * 1024, timeout=60,
                        progress=(lambda done, total: progress(done, total or info.get("size") or 0)) if progress else None)
    except net.NetError as e:
        raise ToolError("No se ha podido descargar el instalador de LibreOffice: {e}", e=e) from e
    try:
        if dest.stat().st_size < 50 * 1024 * 1024:
            raise ToolError("El archivo descargado no parece el instalador de LibreOffice.")
        verify_libreoffice_installer(str(dest))
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return str(dest)


LIBREOFFICE_SIGNER = "The Document Foundation"


def verify_libreoffice_installer(path: str) -> None:
    """Antes de abrir el instalador descargado: comprueba con Windows (Authenticode) que tiene una firma digital
    válida de The Document Foundation. Si no se puede comprobar o no es suya, ToolError y no se abre."""
    if os.name != "nt":
        return
    script = ("$s = Get-AuthenticodeSignature -LiteralPath $env:PDFM_FILE; "
              "Write-Output ([string]$s.Status); Write-Output ([string]$s.SignerCertificate.Subject)")
    env = dict(os.environ, PDFM_FILE=path)        # la ruta va por variable de entorno, no pegada en el script
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-Command", script], capture_output=True, text=True, timeout=60, env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        lines = (r.stdout or "").splitlines()
    except Exception as e:
        raise ToolError("No se ha podido comprobar la firma del instalador de LibreOffice, así que no se abrirá. "
                        "Puedes descargarlo tú desde libreoffice.org.") from e
    status = lines[0].strip() if lines else ""
    subject = lines[1] if len(lines) > 1 else ""
    signed_by_tdf = f"O={LIBREOFFICE_SIGNER}" in subject or f"CN={LIBREOFFICE_SIGNER}" in subject
    if status != "Valid" or not signed_by_tdf:
        raise ToolError("El instalador descargado no tiene una firma válida de The Document Foundation, así que se "
                        "ha borrado sin abrirlo. Puedes descargar LibreOffice tú desde libreoffice.org.")


def run_installer(path: str):
    """Abre el instalador descargado con su propia ventana (como si se hiciera doble clic): el usuario completa la
    instalación él mismo (Siguiente, Instalar, Finalizar), con el control de cuentas de usuario de Windows si hace
    falta. No instala nada en silencio."""
    if os.name == "nt":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


_PS_WORD = r'''
$ErrorActionPreference = "Stop"
$src = $env:PDFM_SRC; $dst = $env:PDFM_DST; $app = $null
try {
  $app = New-Object -ComObject Word.Application
  $app.Visible = $false; $app.DisplayAlerts = 0
  try { $app.AutomationSecurity = 3 } catch {}
  $doc = $app.Documents.Open($src, $false, $true)
  $doc.ExportAsFixedFormat($dst, 17)
  $doc.Close($false)
} finally { if ($app) { $app.Quit() } }
'''
_PS_EXCEL = r'''
$ErrorActionPreference = "Stop"
$src = $env:PDFM_SRC; $dst = $env:PDFM_DST; $app = $null
try {
  $app = New-Object -ComObject Excel.Application
  $app.Visible = $false; $app.DisplayAlerts = $false
  try { $app.AutomationSecurity = 3 } catch {}
  $wb = $app.Workbooks.Open($src, 0, $true)
  $wb.ExportAsFixedFormat(0, $dst)
  $wb.Close($false)
} finally { if ($app) { $app.Quit() } }
'''
_PS_PPT = r'''
$ErrorActionPreference = "Stop"
$src = $env:PDFM_SRC; $dst = $env:PDFM_DST; $app = $null
try {
  $app = New-Object -ComObject PowerPoint.Application
  $p = $app.Presentations.Open($src, -1, 0, 0)
  $p.SaveAs($dst, 32)
  $p.Close()
} finally { if ($app) { $app.Quit() } }
'''


def _kill_office(kind: str):
    exe = {"word": "WINWORD.EXE", "excel": "EXCEL.EXE", "powerpoint": "POWERPNT.EXE"}[kind]
    try:
        subprocess.run(["taskkill", "/F", "/IM", exe], capture_output=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


def office_to_pdf(path: str) -> str:
    """Word/Excel/PowerPoint con el propio Office si está instalado (sin macros, en modo solo lectura) o, si no,
    con LibreOffice. Si no hay ninguno, ToolError explicando qué instalar."""
    ext = Path(path).suffix.lower()
    eng = office_engines()
    kind = ("word" if ext in (".doc", ".docx", ".rtf", ".odt") else
            "excel" if ext in (".xls", ".xlsx", ".ods") else "powerpoint")
    dest = out_path(path, "").with_suffix(".pdf")
    names0 = {"word": "Microsoft Word", "excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint"}
    tried = []
    if eng.get(kind) and OFFICE_COM_ENABLED:
        script = {"word": _PS_WORD, "excel": _PS_EXCEL, "powerpoint": _PS_PPT}[kind]
        env = dict(os.environ, PDFM_SRC=str(Path(path).resolve()), PDFM_DST=str(dest.resolve()))
        try:
            tried.append(names0[kind])
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                "-Command", script], capture_output=True, timeout=180, env=env,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode == 0 and dest.exists():
                return str(dest)
        except subprocess.TimeoutExpired:
            _kill_office(kind)
            raise ToolError("{app} ha tardado demasiado y se ha cancelado la conversión (¿archivo muy grande o con una "
                            "ventana pendiente de confirmar?).", app=names0[kind])
        except Exception:
            pass
    if eng.get("libreoffice"):
        tmp = tempfile.mkdtemp(prefix="pdfm_lo_")
        try:
            tried.append("LibreOffice")
            subprocess.run([eng["libreoffice"], "--headless", "--norestore", "--convert-to", "pdf", "--outdir", tmp,
                            str(Path(path).resolve())], capture_output=True, timeout=240,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            made = Path(tmp) / (Path(path).stem + ".pdf")
            if made.exists():
                shutil.move(str(made), str(dest))
                return str(dest)
        except Exception:
            pass
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    if tried:
        raise ToolError("No se pudo convertir con {apps}: el archivo puede estar dañado, protegido con contraseña o ser "
                        "de un formato que ese programa no abre.", apps=" / ".join(tried))
    raise ToolError("Para convertir Word, Excel o PowerPoint hace falta tener LibreOffice (gratuito, libreoffice.org) "
                    "instalado; no lo he encontrado. Mientras tanto, abre el archivo en su programa y guárdalo como "
                    "PDF (Archivo → Guardar como → PDF).")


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


# ── Convertir desde PDF (PDF a otros formatos) ─────────────────────────────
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
        DOWNLOADS.mkdir(exist_ok=True)
        files = []
        for i in idx:
            pix = doc[i].get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=(ext == "png"))
            img = Image.frombytes("RGBA" if pix.alpha else "RGB", (pix.width, pix.height), pix.samples)
            dest = _unique(DOWNLOADS / f"{stem}_pagina_{i + 1}.{ext}")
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


# ── OCR ───────────────────────────────────────────────────────────────────
# Idiomas que vienen incluidos con el programa (carpeta «tessdata» junto al .exe); el resto se descarga a demanda.
DEFAULT_LANGS = ("spa", "por", "eng")
LANG_NAMES = {
    "spa": "Español", "por": "Portugués", "eng": "Inglés", "fra": "Francés", "deu": "Alemán", "ita": "Italiano",
    "cat": "Catalán", "glg": "Gallego", "eus": "Euskera", "nld": "Neerlandés", "dan": "Danés", "nor": "Noruego",
    "swe": "Sueco", "fin": "Finés", "pol": "Polaco", "ces": "Checo", "slk": "Eslovaco", "slv": "Esloveno",
    "hun": "Húngaro", "ron": "Rumano", "bul": "Búlgaro", "hrv": "Croata", "srp": "Serbio", "ell": "Griego",
    "tur": "Turco", "rus": "Ruso", "ukr": "Ucraniano", "heb": "Hebreo", "ara": "Árabe", "hin": "Hindi",
    "chi_sim": "Chino simplificado", "chi_tra": "Chino tradicional", "jpn": "Japonés", "kor": "Coreano",
    "tha": "Tailandés", "vie": "Vietnamita", "ind": "Indonesio", "lat": "Latín",
}
TESSDATA_FAST_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/{lang}.traineddata"


def user_tessdata_dir() -> Path:
    return userdirs.data_dir() / "tessdata"


def best_tessdata_dir() -> Path:
    """Datos de idioma de alta precisión (tessdata_best): más lentos, pero leen mejor el texto borroso."""
    return userdirs.data_dir() / "tessdata_best"


def best_available(lang: str) -> bool:
    return (best_tessdata_dir() / f"{lang}.traineddata").is_file()


def tessdata_dirs() -> list:
    """Carpetas donde buscar idiomas, por orden: junto al programa (instalador), carpeta del usuario, Tesseract
    instalado, TESSDATA_PREFIX."""
    dirs = []
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    dirs += [base / "tessdata", Path(sys.executable).parent / "tessdata", user_tessdata_dir()]
    for p in (r"C:\Program Files\Tesseract-OCR\tessdata", r"C:\Program Files (x86)\Tesseract-OCR\tessdata",
              "/opt/homebrew/share/tessdata", "/usr/local/share/tessdata", "/usr/share/tessdata",
              "/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tesseract-ocr/4.00/tessdata",
              os.environ.get("TESSDATA_PREFIX") or ""):
        if p:
            dirs.append(Path(p))
    return [d for d in dirs if d.is_dir()]


def available_languages() -> dict:
    """{código: carpeta} de los idiomas con datos disponibles (osd no es un idioma)."""
    found = {}
    for d in tessdata_dirs():
        for f in d.glob("*.traineddata"):
            if f.stem != "osd":
                found.setdefault(f.stem, str(d))
    return found


def ocr_needed_pages(doc, min_chars: int = 25) -> list:
    """Páginas sin texto real (escaneadas)."""
    out = []
    for i in range(len(doc)):
        if len(doc[i].get_text().strip()) < min_chars:
            out.append(i)
    return out


def _ascii_tessdata(languages: list, avail: dict, precise: bool = False) -> str:
    """Tesseract en Windows no abre archivos cuyo camino tenga tildes, ñ u otros caracteres no ASCII (por ejemplo
    una carpeta de usuario con tilde). Se copian los idiomas pedidos a una carpeta de ruta sencilla y se usa esa.
    Con `precise`, cada idioma usa sus datos de alta precisión si están descargados (y si no, los normales)."""
    sub = "tessdata_hq" if precise else "tessdata"
    cands = [Path(tempfile.gettempdir()) / ("pdfm_" + sub)]
    if os.name == "nt":
        cands += [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "PDFManager" / sub,
                  Path(r"C:\Users\Public\PDFManager") / sub]
    for d in cands:
        if not str(d).isascii():
            continue
        try:
            d.mkdir(parents=True, exist_ok=True)
            for lang in languages:
                src = Path(avail[lang]) / f"{lang}.traineddata"
                if precise and best_available(lang):
                    src = best_tessdata_dir() / f"{lang}.traineddata"
                dst = d / f"{lang}.traineddata"
                if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                    shutil.copy2(src, dst)
            return str(d)
        except OSError:
            continue
    if all(str(Path(avail[l])).isascii() for l in languages) and len({avail[l] for l in languages}) == 1:
        return avail[languages[0]]
    raise ToolError("No encuentro una carpeta con ruta sencilla (sin tildes) donde preparar el idioma del OCR.")


# ── Preparación de la imagen para el OCR ─────────────────────────────────
def _pil_from_pix(pix):
    from PIL import Image
    if pix.colorspace is None or pix.colorspace.n != 3 or pix.alpha:
        pix = fitz.Pixmap(fitz.csRGB, pix)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _otsu(a):
    import numpy as np
    hist, _ = np.histogram(a, bins=256, range=(0, 256))
    tot, s = a.size, float(np.dot(np.arange(256), hist))
    sum_b = w_b = 0.0
    best, thr = 0.0, 128
    for k in range(256):
        w_b += hist[k]
        if w_b == 0:
            continue
        w_f = tot - w_b
        if w_f == 0:
            break
        sum_b += k * hist[k]
        v = w_b * w_f * (sum_b / w_b - (s - sum_b) / w_f) ** 2
        if v > best:
            best, thr = v, k
    return thr


def _noise_level(gray) -> tuple:
    """(ruido de fondo, fracción de píxeles sueltos): 0 en imágenes limpias, ~20 en escaneos ruidosos."""
    import numpy as np
    from PIL import ImageFilter
    a = np.asarray(gray, dtype=np.float32)
    med = np.asarray(gray.filter(ImageFilter.MedianFilter(3)), dtype=np.float32)
    gy, gx = np.gradient(np.asarray(gray.filter(ImageFilter.GaussianBlur(1.2)), dtype=np.float32))
    flat = np.hypot(gx, gy) < 2.0
    r = (a - med)[flat] if flat.sum() > 1000 else (a - med).ravel()
    noise = float(1.4826 * np.median(np.abs(r - np.median(r))))
    speck = float((np.abs(a - med) > 90).mean())
    return noise, speck


def _deskew_angle(gray, rng: float = 20.0) -> float:
    """Inclinación del texto (grados a aplicar para enderezarlo), hasta ±20°. Prueba giros y se queda con el que deja
    las líneas de letras más nítidas (las bases de las letras se alinean y el perfil de filas se afila): primero a pasos
    de 1° y después afinando alrededor del mejor."""
    import numpy as np
    from PIL import Image
    sm = gray.resize((700, max(1, int(gray.height * 700 / max(gray.width, 1)))))
    a = np.asarray(sm)
    bw = Image.fromarray(((a < _otsu(a)) * 255).astype(np.uint8))

    def score(ang: float) -> float:
        prof = np.asarray(bw.rotate(float(ang), resample=Image.BILINEAR, fillcolor=0), dtype=np.float32).sum(axis=1)
        return float(np.sum(np.diff(prof) ** 2))
    coarse = {float(x): score(x) for x in np.arange(-rng, rng + 1e-6, 1.0)}
    best = max(coarse, key=coarse.get)
    fine = {float(x): score(x) for x in np.arange(best - 1.0, best + 1.0 + 1e-6, 0.2)}
    best = max(fine, key=fine.get)
    return best if abs(best) >= 0.2 else 0.0


def _deskew_scan(gray, rng: float = 12.0) -> tuple:
    """(grados para enderezar el texto, confianza). La confianza compara lo nítidas que quedan las líneas con el mejor
    giro frente a la media de todos los giros probados: cerca de 1 = no hay líneas de texto claras en esa zona."""
    import numpy as np
    from PIL import Image
    sm = gray.resize((700, max(1, int(gray.height * 700 / max(gray.width, 1)))))
    a = np.asarray(sm)
    if a.size == 0 or float(a.max()) - float(a.min()) < 40:
        return 0.0, 1.0
    bw = Image.fromarray(((a < _otsu(a)) * 255).astype(np.uint8))

    def score(ang: float) -> float:
        prof = np.asarray(bw.rotate(float(ang), resample=Image.BILINEAR, fillcolor=0), dtype=np.float32).sum(axis=1)
        return float(np.sum(np.diff(prof) ** 2))
    coarse = {float(x): score(x) for x in np.arange(-rng, rng + 1e-6, 1.0)}
    best = max(coarse, key=coarse.get)
    fine = {float(x): score(x) for x in np.arange(best - 1.0, best + 1.0 + 1e-6, 0.2)}
    best = max(fine, key=fine.get)
    mean = float(np.mean(list(coarse.values()))) or 1.0
    return best, max(fine.values()) / mean


def _runs_mask(dark, length: int, axis: int):
    """Máscara de los píxeles que forman parte de un tramo recto oscuro de al menos `length` píxeles."""
    import numpy as np
    m = dark if axis == 1 else dark.T
    h, w = m.shape
    if w <= length:
        return np.zeros_like(dark)
    cs = np.cumsum(np.pad(m.astype(np.int32), ((0, 0), (1, 0))), axis=1)
    starts = ((cs[:, length:] - cs[:, :-length]) == length).astype(np.int32)         # inicios de ventanas oscuras
    c2 = np.cumsum(np.pad(starts, ((0, 0), (1, 0))), axis=1)
    n_starts = c2.shape[1] - 1
    out = np.zeros((h, w), dtype=bool)
    idx = np.arange(w)
    hi = np.minimum(idx, n_starts - 1) + 1
    lo = np.maximum(idx - length + 1, 0)
    out = (c2[:, hi] - c2[:, lo]) > 0
    return out if axis == 1 else out.T


def _find_rules(gray):
    """Líneas de tabla: ([(y, x0, x1)], [(x, y0, y1)], máscara de píxeles de línea). Coordenadas en píxeles."""
    import numpy as np
    a = np.asarray(gray)
    dark = a < min(_otsu(a), 140)
    hgt, wid = dark.shape
    band = _text_band_height(gray)                                  # una raya es mucho más larga que una palabra
    mh = _runs_mask(dark, max(60, int(wid * 0.08), int(12 * band)), 1)
    mv = _runs_mask(dark, max(60, int(hgt * 0.05), int(12 * band)), 0)

    def bands(mask, along_rows: bool):
        prof = mask.sum(axis=1 if along_rows else 0)
        thr = (mask.shape[1] if along_rows else mask.shape[0]) * 0.08
        idx = np.nonzero(prof >= thr)[0]
        out, start = [], None
        for i, k in enumerate(idx):
            if start is None:
                start = prev = k
            elif k - prev > 2:
                out.append((start, prev))
                start = k
            prev = k
        if start is not None:
            out.append((start, prev))
        lines = []
        for s, e in out:
            if e - s > 8:                                        # demasiado grueso: es texto o un bloque, no una línea
                continue
            sel = mask[s:e + 1].any(axis=0) if along_rows else mask[:, s:e + 1].any(axis=1)
            pos = np.nonzero(sel)[0]
            if not len(pos):
                continue
            runs, a0, pv = [], pos[0], pos[0]
            for p in pos[1:]:
                if p - pv > 25:
                    runs.append((a0, pv))
                    a0 = p
                pv = p
            runs.append((a0, pv))
            for r0, r1 in runs:
                if r1 - r0 >= (mask.shape[1] if along_rows else mask.shape[0]) * 0.08:
                    # una raya de verdad está aislada: si por encima y por debajo hay tinta (letras), es una línea de texto
                    if along_rows:
                        side_a, side_b = dark[max(0, s - 3):s, int(r0):int(r1) + 1], dark[e + 1:e + 4, int(r0):int(r1) + 1]
                    else:
                        side_a, side_b = dark[int(r0):int(r1) + 1, max(0, s - 3):s], dark[int(r0):int(r1) + 1, e + 1:e + 4]
                    if (side_a.size and side_b.size and side_a.mean() > 0.35 and side_b.mean() > 0.35):
                        continue
                    lines.append(((s + e) / 2.0, float(r0), float(r1)))
        return lines
    h_lines = bands(mh, True)
    v_lines = bands(mv, False)
    if len(h_lines) > 60 or len(v_lines) > 60:                   # demasiadas «líneas»: se está leyendo texto o ruido
        return [], [], None
    clear = mh | mv
    if clear.sum() > 0.35 * max(int(dark.sum()), 1):             # lo detectado es gran parte de la tinta: no son líneas
        return [], [], None
    if clear.any():                                              # engrosa 1 píxel para borrar también el borde
        c = clear.copy()
        c[1:] |= clear[:-1]; c[:-1] |= clear[1:]
        c[:, 1:] |= clear[:, :-1]; c[:, :-1] |= clear[:, 1:]
        clear = c
    return h_lines, v_lines, clear


def _text_band_height(gray) -> float:
    """Alto típico (en píxeles) de una línea de texto: mediana de las franjas de filas con tinta. 0 si no se distingue."""
    import numpy as np
    a = np.asarray(gray)
    dark = a < _otsu(a)
    prof = dark.sum(axis=1).astype(np.float32)
    if prof.max() <= 0:
        return 0.0
    rows = prof > 0.12 * prof.max()
    runs, n = [], 0
    for r in rows:
        if r:
            n += 1
        elif n:
            runs.append(n)
            n = 0
    if n:
        runs.append(n)
    runs = [r for r in runs if r >= 3]                      # las rayas finas (subrayados, líneas de tabla) no cuentan
    return float(np.median(runs)) if runs else 0.0


def prepare_image(pix, enhance: bool = True, dpi: int = 200) -> dict:
    """Imagen lista para el OCR y lo necesario para volver a las coordenadas de la página:
    {"img", "w", "h" (tamaño tras enderezar), "angle", "factor", "h_lines", "v_lines", "noise", "mode"}."""
    import numpy as np
    from PIL import Image, ImageFilter, ImageOps
    im = _pil_from_pix(pix)
    gray = ImageOps.autocontrast(im.convert("L"), cutoff=1)
    band = _text_band_height(gray)
    pre = 1.0
    if 0 < band < 24:                                          # letra muy pequeña (foto de poca resolución): se agranda
        pre = min(4.0, 30.0 / band)                            # antes de limpiar, para que el filtrado no se coma los trazos
        gray = gray.resize((int(gray.width * pre), int(gray.height * pre)), Image.LANCZOS)
        gray = gray.filter(ImageFilter.GaussianBlur(pre * 0.35))   # suaviza los escalones de las letras agrandadas
    mode, factor, angle = "original", 1.0, 0.0
    noise = speck = 0.0
    if enhance:
        noise, speck = _noise_level(gray)
        if noise >= 27 or speck >= 0.04:
            gray = gray.filter(ImageFilter.MedianFilter(3)).filter(ImageFilter.GaussianBlur(1.0))
            mode, factor = "ruido alto", (2.0 if pre == 1.0 else 1.0)
        elif noise >= 3:
            gray = gray.filter(ImageFilter.MedianFilter(3))
            mode, factor = "ruido medio", (1.5 if pre == 1.0 else 1.0)
        else:
            mode, factor = "limpia", (300.0 / dpi if (dpi < 200 and pre == 1.0) else 1.0)
        angle = _deskew_angle(gray)
        if angle:
            gray = gray.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    w, h = gray.size
    h_lines, v_lines, clear = _find_rules(gray) if (enhance and mode != "ruido alto") else ([], [], None)
    if clear is not None and clear.any():
        arr = np.asarray(gray).copy()
        arr[clear] = 255
        gray = Image.fromarray(arr)
    if factor != 1.0:
        gray = gray.resize((int(w * factor), int(h * factor)), Image.LANCZOS)
    return {"img": gray.convert("RGB"), "w": w, "h": h, "angle": angle, "factor": factor,
            "h_lines": h_lines, "v_lines": v_lines, "noise": noise, "mode": mode}


def _text_font():
    for p in (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\calibri.ttf"):
        if os.path.exists(p):
            return p
    return None


def _ocr_layer(prep: dict, lang: str, folder: str):
    """Texto reconocido: [(x0, y0, x1, y1, texto)] en píxeles de la imagen enderezada (sin ampliar)."""
    pm = fitz.Pixmap(fitz.csRGB, prep["img"].width, prep["img"].height, prep["img"].tobytes(), False)
    layer = fitz.open("pdf", pm.pdfocr_tobytes(language=lang, tessdata=folder))
    lp = layer[0]
    sx, sy = prep["img"].width / lp.rect.width, prep["img"].height / lp.rect.height
    f = prep["factor"]
    out = [(w[0] * sx / f, w[1] * sy / f, w[2] * sx / f, w[3] * sy / f, w[4]) for w in lp.get_text("words")]
    layer.close()
    return out


def _page_rect_of(prep: dict, page_rect, w: tuple) -> tuple:
    """Caja de una palabra (píxeles de la imagen enderezada) → puntos de la página original."""
    import math
    cx, cy = prep["w"] / 2.0, prep["h"] / 2.0
    th = math.radians(prep["angle"])
    cs, sn = math.cos(th), math.sin(th)
    pts = []
    for x, y in ((w[0], w[1]), (w[2], w[1]), (w[2], w[3]), (w[0], w[3])):
        dx, dy = x - cx, y - cy
        pts.append((cx + dx * cs - dy * sn, cy + dx * sn + dy * cs))      # inversa del giro de PIL
    kx, ky = page_rect.width / prep["w"], page_rect.height / prep["h"]
    xs, ys = [p[0] * kx for p in pts], [p[1] * ky for p in pts]
    return (min(xs) + page_rect.x0, min(ys) + page_rect.y0, max(xs) + page_rect.x0, max(ys) + page_rect.y0)


def _write_invisible_text(page, words: list, fontfile):
    """Escribe las palabras (en el orden dado) como texto invisible, ajustado a su caja."""
    fname, font = _page_font(page, fontfile, "ocrtxt")
    rot, back = page.rotation, page.derotation_matrix
    failed = 0
    for x0, y0, x1, y1, text in words:
        text = str(text)
        bh, bw = y1 - y0, x1 - x0
        if bh < 1 or bw < 1 or not text.strip():
            continue
        fs = max(3.0, bh * 0.92)
        tl = font.text_length(text, fontsize=fs)
        if tl <= 0:
            continue
        sx = max(0.25, min(4.0, bw / tl))
        base = fitz.Point(x0, y1 - bh * 0.2)
        try:
            base = base * back                                 # las cajas están como se ve la página, con su giro
            page.insert_text(base, text, fontsize=fs, fontname=fname, render_mode=3,
                             morph=(base, fitz.Matrix(sx, 1) * fitz.Matrix(rot)))
        except Exception:
            failed += 1                                        # una palabra rara no estropea la página…
    if failed and failed >= len(words) / 2:                    # …pero si fallan casi todas, no se da por bueno
        raise ToolError("No se ha podido escribir el texto reconocido en el PDF.")


def native_dpi(page) -> float:
    """Resolución real del escaneo de la página (píxeles de su imagen principal por pulgada), 0 si no hay."""
    try:
        best, area = 0.0, 0.0
        for info in page.get_image_info():
            bw = info["bbox"][2] - info["bbox"][0]
            bh = info["bbox"][3] - info["bbox"][1]
            if bw > 0 and bw * bh > area:
                area, best = bw * bh, info["width"] * 72.0 / bw
        return best
    except Exception:
        return 0.0


def render_dpi_for(page, dpi: int) -> int:
    """Se lee a la resolución del propio escaneo (sin reescalar, que disimula el ruido y emborrona), con un tope
    según la calidad elegida; si la página no es una imagen, a la calidad elegida."""
    nat = native_dpi(page)
    if nat <= 0:
        return dpi
    cap = {150: 220, 200: 300, 300: 400}.get(dpi, int(dpi * 1.4))
    return int(max(100, min(nat, cap)))


# ── Motor RapidOCR (redes neuronales, local y gratuito): mejor que Tesseract en fotos y baja calidad ──
_RAPID = None


def rapid_available() -> bool:
    try:
        import rapidocr  # noqa: F401
        return True
    except Exception:
        return False


def _rapid_engine():
    global _RAPID
    if _RAPID is None:
        from rapidocr import RapidOCR
        _RAPID = RapidOCR()
    return _RAPID


def _prepare_rapid(pix, enhance: bool) -> dict:
    """Imagen para RapidOCR y lo necesario para volver a las coordenadas de la página (igual que prepare_image): gira la
    página hasta que el texto quede recto y agranda si la letra es diminuta. No limpia ni borra rayas (la red lo tolera)."""
    from PIL import Image, ImageOps
    im = _pil_from_pix(pix)
    w, h = im.size
    gray = ImageOps.autocontrast(im.convert("L"), cutoff=1)
    angle = 0.0
    if enhance:
        angle = _deskew_angle(gray)
        if angle:
            im = im.rotate(angle, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
            gray = gray.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    h_lines, v_lines, _clear = _find_rules(gray) if enhance else ([], [], None)
    factor = 1.0                                               # RapidOCR ya redimensiona por su cuenta: agrandar no ayuda
    return {"img": im, "w": w, "h": h, "angle": angle, "factor": factor, "h_lines": h_lines, "v_lines": v_lines,
            "noise": 0.0, "mode": "rapidocr"}


def _rapid_words(prep: dict) -> list:
    """Palabras [(x0, y0, x1, y1, texto)] en el espacio (w, h) de la imagen enderezada. RapidOCR da líneas con su caja:
    cada línea se reparte entre sus palabras en proporción a su número de caracteres."""
    import numpy as np
    res = _rapid_engine()(np.ascontiguousarray(np.asarray(prep["img"].convert("RGB"))[:, :, ::-1]))   # BGR, como OpenCV
    boxes = getattr(res, "boxes", None)
    txts = getattr(res, "txts", None)
    if boxes is None or not txts:
        return []
    f = prep["factor"]
    out = []
    for box, txt in zip(boxes, txts):
        xs = [float(p[0]) / f for p in box]
        ys = [float(p[1]) / f for p in box]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        parts = str(txt).split()
        if not parts:
            continue
        total = sum(len(s) for s in parts) + (len(parts) - 1)
        cur = x0
        for s in parts:
            wpx = (x1 - x0) * len(s) / total
            out.append((cur, y0, cur + wpx, y1, s))
            cur += wpx + (x1 - x0) / total
    return out


def ocr_page_words(page, languages: list, dpi: int = 200, enhance: bool = True, folder: str = "",
                   engine: str = "tesseract") -> dict:
    """OCR de una página sin modificarla: palabras, bloques de maquetación y cómo se ha preparado la imagen."""
    import layout_tools as lt
    dpi = render_dpi_for(page, dpi)
    if engine == "rapid" and rapid_available():
        nat = native_dpi(page)                                 # a la resolución real de la imagen: sin reescalar píxeles
        pix = page.get_pixmap(dpi=int(round(nat)) if nat > 0 else dpi)
        prep = _prepare_rapid(pix, enhance)
        words = _rapid_words(prep)
    else:
        pix = page.get_pixmap(dpi=dpi)
        prep = prepare_image(pix, enhance, dpi)
        words = _ocr_layer(prep, "+".join(languages), folder)
    blocks = lt.analyze(words, prep["h_lines"], prep["v_lines"])
    return {"prep": prep, "words": words, "blocks": blocks}


def ocr(path: str, languages: list, dpi: int = 200, only_scanned: bool = True, password: str = "",
        progress=None, enhance: bool = True, precise: bool = False, engine: str = "tesseract",
        review: bool = False) -> dict:
    """Añade una capa de texto invisible a las páginas escaneadas: la página original NO se toca (misma imagen,
    mismo peso), pero pasa a poder buscarse y copiarse, con el texto en orden de lectura (columnas separadas,
    tablas por filas, párrafos). `enhance` prepara la imagen (ruido, inclinación, líneas de tabla) antes de leer.
    `languages` p. ej. ['spa', 'eng']. progress(i, n) opcional.
    Con `review` no se escribe nada: se devuelve el texto leído de cada página (por líneas y con su posición) para que
    la persona lo revise y lo corrija; después `ocr_apply` guarda el resultado."""
    use_rapid = engine == "rapid" and rapid_available()
    avail = available_languages()
    missing = [l for l in languages if l not in avail]
    if not use_rapid and (not languages or missing):
        raise ToolError("Faltan los datos del idioma: {langs}",
                        langs=", ".join(tr(LANG_NAMES.get(l, l)) for l in (missing or ["?"])))
    folder = "" if use_rapid else _ascii_tessdata(languages, avail, precise)
    doc = _open(path, password)
    try:
        pages = ocr_needed_pages(doc) if only_scanned else list(range(len(doc)))
        if not pages:
            raise ToolError("Todas las páginas ya tienen texto: no hay nada que reconocer.")
        import layout_tools as lt
        fontfile = _text_font()
        n_words = n_tables = 0
        pages_data, rotated = [], []
        fixer = numfix.NumberFixer(languages)          # separadores de miles/decimales mal leídos
        for k, i in enumerate(pages):
            if progress:
                progress(k, len(pages))
            page = doc[i]
            if page.rotation and not use_rapid:                   # página girada: se reemplaza por su versión con texto
                if review:
                    rotated.append(i)
                    continue
                _ocr_replace_page(doc, i, "+".join(languages), folder, dpi)
                n_words += len(doc[i].get_text().split())
                continue
            res = ocr_page_words(page, languages, dpi, enhance, folder, "rapid" if use_rapid else "tesseract")
            prep = res["prep"]
            ordered = [(*_page_rect_of(prep, page.rect, w), w[4]) for w in lt.ordered_words(res["blocks"])]
            if not review:
                fixer.learn(ordered)
                ordered, _info = fixer.fix(ordered)
            n_words += len(ordered)
            n_tables += sum(1 for b in res["blocks"] if b.kind == "table")
            if review:
                pages_data.append(_review_page(i, page, res, fixer))
                continue
            _write_invisible_text(page, ordered, fontfile)
        if review:
            if progress:
                progress(len(pages), len(pages))
            return {"review": True, "src": path, "password": password, "pages": pages_data, "rotated": rotated,
                    "languages": list(languages), "precise": precise, "dpi": dpi, "words": n_words,
                    "tables": n_tables, "n_pages": len(pages)}
        try:
            doc.subset_fonts()
        except Exception:
            pass
        dest = out_path(path, "_ocr")
        doc.save(str(dest), garbage=4, deflate=True)
    finally:
        doc.close()
    if progress:
        progress(len(pages), len(pages))
    return {"out": str(dest), "pages": len(pages), "words": n_words, "tables": n_tables}


# ── Revisión del texto reconocido ───────────────────────────────────────
def _group_lines(words: list) -> list:
    """Palabras en orden de lectura → líneas [{"words", "bbox", "text"}] (misma altura, avanzando hacia la derecha)."""
    lines: list = []
    for w in words:
        if lines:
            cur = lines[-1]
            ov = min(cur["y1"], w[3]) - max(cur["y0"], w[1])
            h = min(cur["y1"] - cur["y0"], w[3] - w[1])
            if h > 0 and ov > 0.5 * h and w[0] > cur["words"][-1][0] - 0.3 * h:
                cur["words"].append(w)
                cur["y0"], cur["y1"] = min(cur["y0"], w[1]), max(cur["y1"], w[3])
                continue
        lines.append({"words": [w], "y0": w[1], "y1": w[3]})
    out = []
    for ln in lines:
        ws = ln["words"]
        out.append({"words": ws, "text": " ".join(str(w[4]) for w in ws),
                    "bbox": (min(w[0] for w in ws), ln["y0"], max(w[2] for w in ws), ln["y1"])})
    return out


def _review_page(i: int, page, res: dict, fixer=None) -> dict:
    """Lo leído en una página, en puntos de página: líneas (con su bloque), rayas de tabla y tamaño. Con `fixer` se
    corrigen los separadores de las cantidades y cada línea lleva en «marks» las palabras corregidas o dudosas."""
    prep = res["prep"]
    blocks_ws = [[(*_page_rect_of(prep, page.rect, w), w[4]) for w in b.ordered if str(w[4]).strip()]
                 for b in res["blocks"]]
    info = {}
    if fixer is not None:
        fixer.learn([w for ws in blocks_ws for w in ws])
        fixed = []
        for ws in blocks_ws:
            ws, inf = fixer.fix(ws)
            info.update(inf)
            fixed.append(ws)
        blocks_ws = fixed
    lines = []
    for bi, ws in enumerate(blocks_ws):
        for ln in _group_lines(ws):
            ln["block"] = bi
            marks = {wi: info[k] for wi, w in enumerate(ln["words"])
                     if (k := tuple(round(float(v), 2) for v in w[:4])) in info}
            if marks:
                ln["marks"] = marks
            lines.append(ln)
    rules = []
    for y, x0, x1 in prep.get("h_lines", []):
        rules.append(_page_rect_of(prep, page.rect, (x0, y, x1, y)))
    for x, y0, y1 in prep.get("v_lines", []):
        rules.append(_page_rect_of(prep, page.rect, (x, y0, x, y1)))
    r = page.rect
    return {"index": i, "rect": (r.x0, r.y0, r.x1, r.y1), "lines": lines, "rules": rules}


def review_text(pd: dict) -> str:
    """Texto de una página para editarlo: una línea por renglón y una línea en blanco entre bloques."""
    out, prev = [], None
    for ln in pd["lines"]:
        if prev is not None and ln.get("block") != prev:
            out.append("")
        out.append(ln["text"])
        prev = ln.get("block")
    return "\n".join(out)


def align_lines(old: list, new: list) -> list:
    """Empareja las líneas antiguas con las editadas: [(i_antigua | None, j_nueva | None)] en orden."""
    import difflib
    res = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            res += [(i1 + k, j1 + k) for k in range(i2 - i1)]
        elif tag == "replace":
            n = min(i2 - i1, j2 - j1)
            res += [(i1 + k, j1 + k) for k in range(n)]
            res += [(i1 + k, None) for k in range(n, i2 - i1)]
            res += [(None, j1 + k) for k in range(n, j2 - j1)]
        elif tag == "delete":
            res += [(i, None) for i in range(i1, i2)]
        else:
            res += [(None, j) for j in range(j1, j2)]
    return res


def _line_words(bbox: tuple, old_words: list, text: str) -> list:
    """Reparte el texto corregido de una línea en palabras con caja. Si hay las mismas palabras que antes, cada una
    conserva su sitio; si no, se reparten a lo ancho de la línea en proporción a su longitud."""
    parts = text.split()
    if not parts:
        return []
    if len(parts) == len(old_words):
        return [(*w[:4], s) for w, s in zip(old_words, parts)]
    x0, y0, x1, y1 = bbox
    total = sum(len(s) for s in parts) + len(parts) - 1
    cur, out = x0, []
    for s in parts:
        wpx = (x1 - x0) * len(s) / total
        out.append((cur, y0, cur + wpx, y1, s))
        cur += wpx + (x1 - x0) / total
    return out


def edited_lines(pd: dict, new_text: str) -> list:
    """Líneas finales de una página tras la corrección de la persona (con posición): las que no cambian se quedan donde
    estaban, las corregidas conservan su sitio y las nuevas se colocan bajo la anterior."""
    old = pd["lines"]
    new = [s.strip() for s in new_text.split("\n") if s.strip()]
    x0p, y0p, x1p, y1p = pd["rect"]
    out, prev = [], None
    for oi, nj in align_lines([l["text"] for l in old], new):
        if nj is None:
            continue
        if oi is not None:
            ln = old[oi]
            ln = {"bbox": ln["bbox"], "text": new[nj], "block": ln.get("block", 0),
                  "words": _line_words(ln["bbox"], ln["words"], new[nj]) if new[nj] != ln["text"] else ln["words"]}
        else:
            if prev is not None:
                a, b, c, d = prev["bbox"]
                h = max(d - b, 8.0)
                box = (a, min(d, y1p - h), a + max((c - a) * len(new[nj]) / max(1, len(prev["text"])), 20.0),
                       min(d + h, y1p))
                blk = prev["block"]
            else:
                box, blk = (x0p + 36, y0p + 36, x1p - 36, y0p + 48), 0
            ln = {"bbox": box, "text": new[nj], "block": blk, "words": _line_words(box, [], new[nj])}
        out.append(ln)
        prev = ln
    return out


def _draw_page_text(newp, lines: list, rules: list, fontfile):
    """Dibuja a la vista el texto de las líneas (cada palabra en su caja) y las rayas de las tablas."""
    for x0, y0, x1, y1 in rules:
        newp.draw_line((x0, y0), (x1, y1), color=(0.45, 0.45, 0.45), width=0.6)
    if fontfile:
        newp.insert_font(fontname="ocrdraw", fontfile=fontfile)
        font = fitz.Font(fontfile=fontfile)
        fname = "ocrdraw"
    else:
        font, fname = fitz.Font("helv"), "helv"
    helv = fitz.Font("helv")
    for ln in lines:
        words = ln["words"]
        if not words:
            continue
        bh = max(w[3] - w[1] for w in words)
        cap = max(4.0, bh * 0.85)
        base = ln["bbox"][3] - bh * 0.2
        runs, cur = [], [words[0]]                       # tramos de texto continuo (se separan en huecos grandes: columnas)
        for prev, w in zip(words, words[1:]):
            if w[0] - prev[2] <= bh * 0.9:
                cur.append(w)
            else:
                runs.append(cur)
                cur = [w]
        runs.append(cur)
        texts = [(r[0][0], r[-1][2], " ".join(str(w[4]) for w in r)) for r in runs]
        latin = all(ord(c) < 256 for _a, _b, s in texts for c in s)      # Helvetica estándar: espacios normales al copiar
        f_obj, f_name = (helv, "helv") if latin else (font, fname)
        fs = cap                                         # un solo tamaño por línea: el que cabe en todos sus tramos
        for x0, x1, s in texts:
            tl = f_obj.text_length(s, fontsize=cap)
            if tl > 0:
                fs = min(fs, cap * (x1 - x0) / tl)
        fs = max(cap * 0.5, fs)
        for x0, x1, s in texts:
            try:
                newp.insert_text((x0, base), s, fontname=f_name, fontsize=fs, color=(0, 0, 0))
            except Exception:
                pass


def ocr_apply(review: dict, texts: dict, searchable: bool = True, redrawn: bool = False, progress=None) -> dict:
    """Guarda lo revisado. `texts` = {índice de página: texto corregido}. `searchable`: el PDF de siempre con la imagen y
    el texto (corregido) invisible detrás. `redrawn`: PDF nuevo en el que el texto se dibuja a la vista, sin la imagen.
    Devuelve {"out": ruta del primero, "outs": [rutas], "pages", "words"}."""
    src = review["src"]
    doc = _open(src, review.get("password", ""))
    outs, n_words = [], 0
    final = {}
    try:
        for pd in review["pages"]:
            final[pd["index"]] = edited_lines(pd, texts.get(pd["index"], review_text(pd)))
        fontfile = _text_font()
        total = len(final) + 1
        if searchable:
            if review["rotated"]:
                avail = available_languages()
                folder = _ascii_tessdata(review["languages"], avail, review.get("precise", False))
                for i in review["rotated"]:
                    _ocr_replace_page(doc, i, "+".join(review["languages"]), folder, review.get("dpi", 200))
            for k, (i, lines) in enumerate(final.items()):
                if progress:
                    progress(k, total)
                words = [w for ln in lines for w in ln["words"]]
                _write_invisible_text(doc[i], words, fontfile)
                n_words += len(words)
            try:
                doc.subset_fonts()
            except Exception:
                pass
            dest = out_path(src, "_ocr")
            doc.save(str(dest), garbage=4, deflate=True)
            outs.append(str(dest))
        else:
            n_words = sum(len(ln["words"]) for ls in final.values() for ln in ls)
        if redrawn:
            new = fitz.open()
            rules = {pd["index"]: pd["rules"] for pd in review["pages"]}
            orig = _open(src, review.get("password", ""))
            try:
                for i in range(orig.page_count):
                    if i in final:
                        r = orig[i].rect
                        np_ = new.new_page(width=r.width, height=r.height)
                        _draw_page_text(np_, final[i], rules.get(i, []), fontfile)
                    else:
                        new.insert_pdf(orig, from_page=i, to_page=i)
                dest2 = out_path(src, "_texto")
                new.save(str(dest2), garbage=4, deflate=True)
                outs.append(str(dest2))
            finally:
                orig.close()
                new.close()
    finally:
        doc.close()
    if progress:
        progress(1, 1)
    return {"out": outs[0], "outs": outs, "pages": len(final), "words": n_words}


def _ocr_replace_page(doc, i: int, lang: str, folder: str, dpi: int):
    """Plan B para páginas con giro: se sustituye la página por una imagen con la capa de texto."""
    page = doc[i]
    pm = page.get_pixmap(dpi=dpi)
    layer = fitz.open("pdf", pm.pdfocr_tobytes(language=lang, tessdata=folder))
    keep = page.rect
    new = doc.new_page(pno=i + 1, width=keep.width, height=keep.height)
    new.show_pdf_page(new.rect, layer, 0)
    layer.close()
    doc.delete_page(i)


TESSDATA_BEST_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/main/{lang}.traineddata"


def download_language(lang: str, timeout: int = 60, dest_dir: Path | None = None, best: bool = False) -> Path:
    """Descarga los datos de un idioma (tessdata_fast, o tessdata_best con `best`, de los autores de Tesseract) a la
    carpeta del usuario."""
    if lang not in LANG_NAMES:
        raise ToolError("Idioma no válido.")
    dest_dir = Path(dest_dir) if dest_dir else (best_tessdata_dir() if best else user_tessdata_dir())
    dest_dir.mkdir(parents=True, exist_ok=True)
    import net
    try:
        data = net.get_bytes((TESSDATA_BEST_URL if best else TESSDATA_FAST_URL).format(lang=lang), "github",
                             max_bytes=80 * 1024 * 1024, timeout=max(timeout, 180 if best else 0))
    except net.NetError as e:
        raise ToolError("No se pudo descargar el idioma: {e}", e=e) from e
    if len(data) < 50_000:
        raise ToolError("El archivo descargado no parece un idioma válido.")
    target = dest_dir / f"{lang}.traineddata"
    part = target.with_name(target.name + ".part")             # si se corta a medias, no queda un idioma roto
    part.write_bytes(data)
    part.replace(target)
    return target


# ── Maquetación de una página para copiar zonas ──────────────────────────
def page_layout(page, languages: list | None = None, dpi: int = 200, enhance: bool = True,
                engine: str = "tesseract") -> dict:
    """Palabras, líneas y bloques de una página, listos para copiar zonas. Si la página tiene texto se usa tal cual;
    si es un escaneo se reconoce al momento (no se modifica el PDF). Todo queda en un mismo sistema de coordenadas
    ("espacio de análisis"), que para un escaneo girado es el de la imagen enderezada. Devuelve
    {"words", "h_lines", "v_lines", "blocks", "ocr", "angle", "w", "h", "rect"}."""
    import layout_tools as lt
    rect = page.rect
    words = [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]
    if len(" ".join(w[4] for w in words)) >= 25:
        hl, vl = lt.lines_from_page(page)
        return {"words": words, "h_lines": hl, "v_lines": vl, "blocks": lt.analyze(words, hl, vl), "ocr": False,
                "angle": 0.0, "w": rect.width, "h": rect.height, "rect": rect}
    avail = available_languages()
    langs = [l for l in (languages or []) if l in avail] or [l for l in DEFAULT_LANGS if l in avail][:1]
    use_rapid = engine == "rapid" and rapid_available()
    if not langs and not use_rapid:
        raise ToolError("Esta página es una imagen y no hay ningún idioma de OCR instalado (Herramientas → OCR).")
    folder = "" if use_rapid else _ascii_tessdata(langs, avail)
    res = ocr_page_words(page, langs, dpi, enhance, folder, "rapid" if use_rapid else "tesseract")
    prep = res["prep"]
    return {"words": res["words"], "h_lines": [(y / 1.0, x0, x1) for y, x0, x1 in prep["h_lines"]],
            "v_lines": prep["v_lines"], "blocks": res["blocks"], "ocr": True, "angle": prep["angle"],
            "w": prep["w"], "h": prep["h"], "rect": rect, "langs": langs}


def to_analysis_rect(entry: dict, rect: tuple) -> tuple:
    """Rectángulo en puntos de página → espacio de análisis de `page_layout`."""
    if not entry["ocr"]:
        return rect
    import math
    r = entry["rect"]
    kx, ky = entry["w"] / r.width, entry["h"] / r.height
    cx, cy = entry["w"] / 2.0, entry["h"] / 2.0
    th = math.radians(entry["angle"])
    cs, sn = math.cos(th), math.sin(th)
    pts = []
    for x, y in ((rect[0], rect[1]), (rect[2], rect[1]), (rect[2], rect[3]), (rect[0], rect[3])):
        px, py = (x - r.x0) * kx, (y - r.y0) * ky
        dx, dy = px - cx, py - cy
        pts.append((cx + dx * cs + dy * sn, cy - dx * sn + dy * cs))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def from_analysis_rect(entry: dict, rect: tuple) -> tuple:
    """Rectángulo del espacio de análisis → puntos de página (para dibujar en pantalla)."""
    if not entry["ocr"]:
        return rect
    prep = {"w": entry["w"], "h": entry["h"], "angle": entry["angle"]}
    return _page_rect_of(prep, entry["rect"], rect)


def tables_to_xlsx(tables: list, dest: str) -> str:
    """Guarda cada tabla en una hoja de Excel. Los números con formato español (3.600,00 €) pasan a ser números y los
    porcentajes, porcentajes; los códigos (08001, cuentas largas) se quedan como texto para no perder cifras."""
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    if not tables:
        raise ToolError("No hay tablas que guardar.")
    wb = Workbook()
    wb.remove(wb.active)
    for n, rows in enumerate(tables, 1):
        ws = wb.create_sheet(tr("Tabla {n}", n=n))
        for i, r in enumerate(rows, 1):
            for j, text in enumerate(r, 1):
                value = _to_cell(ILLEGAL_CHARACTERS_RE.sub("", str(text or "")))
                if value == "":
                    continue
                cell = ws.cell(row=i, column=j)
                cell.value = value
                if isinstance(value, str):
                    cell.data_type = "s"              # «=…» en un PDF es texto, nunca una fórmula que Excel ejecute
                elif str(text).strip().endswith("%"):
                    cell.number_format = "0.00%" if "," in str(text) else "0%"
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 8), 60)
    wb.save(dest)
    return dest


def _to_cell(text: str):
    """Número (int o float; los porcentajes, en tanto por uno) si lo es sin perder nada; si no, el mismo texto."""
    s = (text or "").strip()
    m = re.fullmatch(r"([-+]?)\s?([€$£]?)\s?(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?\s?([€$£%]?)", s)
    if not m:
        return s
    whole, dec = m.group(3).replace(".", ""), m.group(4)
    if (len(whole) > 1 and whole[0] == "0") or len(whole) > 15 or m.group(1) == "+":
        return s                                      # código postal, cuenta, teléfono con prefijo: no son cantidades
    num = float(whole + ("." + dec if dec else ""))
    if m.group(1) == "-":
        num = -num
    if m.group(5) == "%":
        return round(num / 100, 10)
    return int(num) if num == int(num) and not dec else num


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
