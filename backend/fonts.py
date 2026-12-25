# -*- coding: utf-8 -*-
"""Escribir texto en una página con una fuente que tenga todos los caracteres."""
import itertools
from pathlib import Path

import winfonts

from .common import fitz

_SYMBOL_FONT_FILE = Path(r"C:\Windows\Fonts\seguisym.ttf")
_FONT_SEQ = itertools.count(1)    # nombre de fuente nuevo en cada dibujo (reutilizarlo tras redactar la pierde)
_IGNORED_CHARS = {"\ufe0f", "\ufe0e", "\u200d"}   # selectores de variante y unión de emojis


def _rgb_tuple(color) -> tuple[float, float, float]:
    """Color de un span de PyMuPDF (entero 0xRRGGBB) -> (r, g, b) de 0 a 1."""
    c = int(color or 0)
    return ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255)


def _insert_text_with_fallback(page, pos, text: str, size: float, fontfile: str | None = None,
                               color=(0, 0, 0), base14: str = "helv"):
    """Inserta texto en pos. Los caracteres que la fuente principal no tiene
    (emojis, símbolos) se dibujan con Segoe UI Symbol, en monocromo. Sin esos
    caracteres usa insert_text normal, igual que antes. base14 es la fuente
    de respaldo (helv, hebo, heit, hebi) cuando no hay archivo de fuente."""
    text = "".join(c for c in text if c not in _IGNORED_CHARS)
    if not fontfile:
        # Las fuentes base (helv…) chocan con las que ya tiene la página y salen con otra
        # codificación («Pág.» → «PÆg.»). Arial tiene la misma métrica que Helvetica y un nombre propio.
        fontfile = winfonts.find_styled_font("Arial", base14 in ("hebo", "hebi"), base14 in ("heit", "hebi"))
    main = fitz.Font(fontfile=fontfile) if fontfile else fitz.Font(base14)
    missing = [c for c in text if c.strip() and not main.has_glyph(ord(c))]
    if not missing or not _SYMBOL_FONT_FILE.is_file():
        # Con archivo, el nombre debe ser único: si coincide con una fuente que la
        # página ya usa (p. ej. "helv"), PyMuPDF reutiliza esa y ignora el archivo.
        kwargs = ({"fontfile": fontfile, "fontname": f"wf_{Path(fontfile).stem}_{page.xref}_{next(_FONT_SEQ)}"}
                  if fontfile else {"fontname": base14})
        page.insert_text(pos, text, fontsize=size, color=color, **kwargs)
        return
    symbols = fitz.Font(fontfile=str(_SYMBOL_FONT_FILE))
    tw = fitz.TextWriter(page.rect)
    cursor = fitz.Point(pos)
    runs: list[tuple[str, fitz.Font]] = []
    for c in text:
        use_symbols = c.strip() and not main.has_glyph(ord(c)) and symbols.has_glyph(ord(c))
        font = symbols if use_symbols else main
        if runs and runs[-1][1] is font:
            runs[-1] = (runs[-1][0] + c, font)
        else:
            runs.append((c, font))
    for run, font in runs:
        tw.append(cursor, run, font=font, fontsize=size)
        cursor = tw.last_point
    tw.write_text(page, color=color)


def _resolve_font(source_font: str, family, bold, italic):
    """(archivo de fuente o None, familia, base14 de respaldo, negrita, cursiva)."""
    src_bold, src_italic = winfonts.style_from_ps_name(source_font)
    bold = src_bold if bold is None else bold
    italic = src_italic if italic is None else italic
    matched_file, found_family = None, ""
    if family:
        matched_file, found_family = winfonts.find_styled_font(family, bold, italic), family
    elif source_font:
        matched_file, found_family = winfonts.find_font_file(source_font)
        if matched_file and (bold or italic):
            matched_file = winfonts.find_styled_font(found_family, bold, italic) or matched_file
    base14 = {(False, False): "helv", (True, False): "hebo",
              (False, True): "heit", (True, True): "hebi"}[(bool(bold), bool(italic))]
    return matched_file, found_family, base14
